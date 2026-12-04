"""Stage 5: validation tests behind docs/validation_memo.md.

1. Challenger: gradient-boosted trees (XGBoost) on the same data and inputs as the logistic PD model.
2. Crisis hold-out: refit the PD model without the 2007-2009 cohorts and see whether it predicts them.
3. Population stability (PSI): has the book moved away from the data the model was trained on?
4. Sensitivity: how far does lifetime expected loss move when one assumption is changed?

Usage:  python -m ecl.validation      (run ecl.pd_model, ecl.lgd_model and ecl.ecl_engine first)
Writes outputs/val_*.csv
"""
import copy
import json
from pathlib import Path

import duckdb
import numpy as np
import pandas as pd
import xgboost as xgb
from sklearn.metrics import roc_auc_score

from . import pd_model
from .ecl_engine import SNAPSHOT_YEAR, make_path, prepare, project, snapshot_sql

ROOT = Path(__file__).resolve().parents[2]
OUT = ROOT / "outputs"
ALL = pd_model.LOAN_FEATURES + pd_model.MACRO_FEATURES


def psi(expected, actual, bins=10):
    """Population stability index. Under 0.1 stable, 0.1-0.25 some shift, above 0.25 a different population."""
    edges = np.unique(np.quantile(expected, np.linspace(0, 1, bins + 1)))
    edges[0], edges[-1] = -np.inf, np.inf
    e = np.histogram(expected, edges)[0] / len(expected)
    a = np.histogram(actual, edges)[0] / len(actual)
    e, a = np.clip(e, 1e-6, None), np.clip(a, 1e-6, None)
    return float(((a - e) * np.log(a / e)).sum())


def challenger(panel, book, sa_year1, base_year1):
    train = panel[panel["sample"] == "train"]
    test = panel[panel["sample"] == "test"]
    Xtr, Xte = pd_model.features(train)[ALL], pd_model.features(test)[ALL]
    model = xgb.XGBClassifier(n_estimators=400, max_depth=4, learning_rate=0.05, subsample=0.8,
                              colsample_bytree=0.8, tree_method="hist", eval_metric="logloss", random_state=0)
    model.fit(Xtr, train.default_12m.astype(int))
    panel["pd_xgb"] = model.predict_proba(pd_model.features(panel)[ALL])[:, 1]
    test = panel[panel["sample"] == "test"]

    rows = []
    for name, col in (("logistic regression", "pd"), ("XGBoost challenger", "pd_xgb")):
        on_time = test[test.months_delq == 0]
        for label, d in (("train 2005-15", panel[panel["sample"] == "train"]), ("test (out-of-time)", test)):
            y = d.default_12m.astype(int)
            rows.append({"model": name, "sample": label, "auc": roc_auc_score(y, d[col]),
                         "gini": 2 * roc_auc_score(y, d[col]) - 1, "actual_rate": y.mean(), "predicted_rate": d[col].mean()})
        rows[-1]["auc_on_time_loans"] = roc_auc_score(on_time.default_12m.astype(int), on_time[col])
    comp = pd.DataFrame(rows)
    comp.to_csv(OUT / "val_challenger_comparison.csv", index=False)
    print("\nChallenger comparison:\n", comp.round(4).to_string(index=False))

    by = panel.groupby(["cohort", "sample"]).agg(actual=("default_12m", "mean"), logistic=("pd", "mean"),
                                                xgboost=("pd_xgb", "mean")).reset_index()
    by.to_csv(OUT / "val_challenger_by_cohort.csv", index=False)
    print("\nBy cohort:\n", by.round(4).to_string(index=False))
    t = by[by["sample"] == "test"]
    print("mean abs error of cohort default rate on test cohorts: logistic "
          f"{(t.logistic - t.actual).abs().mean():.4%}, xgboost {(t.xgboost - t.actual).abs().mean():.4%}")

    # What drives each model: average size of each input's contribution to the score (log-odds), same 200k test loans
    samp = Xte.sample(200_000, random_state=0)
    contrib = model.get_booster().predict(xgb.DMatrix(samp), pred_contribs=True)[:, :-1]
    pj = json.load(open(OUT / "pd_model.json"))["development"]
    imp = pd.DataFrame({"xgboost_shap": np.abs(contrib).mean(axis=0),
                        "logistic": [np.abs(pj[c] * (samp[c] - Xtr[c].mean())).mean() for c in ALL]}, index=ALL)
    imp["rank_xgboost"] = imp.xgboost_shap.rank(ascending=False).astype(int)
    imp["rank_logistic"] = imp.logistic.rank(ascending=False).astype(int)
    imp = imp.sort_values("rank_logistic")
    imp.to_csv(OUT / "val_driver_importance.csv")
    print("\nDriver importance (mean absolute contribution to log-odds):\n", imp.round(4).to_string())
    print("rank correlation:", round(imp.rank_xgboost.corr(imp.rank_logistic, method="spearman"), 3))

    # Behaviour under stress: year-1 PD of today's book when the economy is pushed past anything in training
    rows = []
    for label, m in (("baseline 2026", base_year1), ("severely adverse 2026", sa_year1),
                     ("worst year in training (2008 cohort)", {"d_unemp": 3.0, "hpi_growth": sa_year1["hpi_growth"]})):
        b = book.assign(d_unemp_12m=m["d_unemp"], hpi_growth_12m=m["hpi_growth"])
        Xb = pd_model.features(b)[ALL]
        z = pj["const"] + sum(pj[c] * Xb[c] for c in ALL)
        rows.append({"economy": label, "d_unemp": m["d_unemp"], "hpi_growth": m["hpi_growth"],
                     "logistic_pd": float((1 / (1 + np.exp(-z))).mean()), "xgboost_pd": float(model.predict_proba(Xb)[:, 1].mean())})
    st = pd.DataFrame(rows)
    st.to_csv(OUT / "val_challenger_under_stress.csv", index=False)
    print("\nYear-1 PD of the December 2025 book:\n", st.round(4).to_string(index=False))
    pd.Series({"spearman_rank_correlation": imp.rank_xgboost.corr(imp.rank_logistic, method="spearman"),
               "cohort_mae_logistic": (t.logistic - t.actual).abs().mean(), "cohort_mae_xgboost": (t.xgboost - t.actual).abs().mean()}
              ).to_csv(OUT / "val_challenger_summary.csv", header=["value"])


def crisis_holdout(panel):
    """Could the model have predicted the crisis if it had never seen it?"""
    crisis = [2007, 2008, 2009]
    tr = panel[(panel["sample"] == "train") & ~panel.cohort.isin(crisis)]
    m = pd_model.fit(tr, ALL)
    ho = panel[panel.cohort.isin(crisis)].copy()
    ho["pd_holdout"] = pd_model.predict(m, ho)
    t = ho.groupby("cohort").agg(loans=("pd", "size"), actual=("default_12m", "mean"),
                                 model_trained_with_crisis=("pd", "mean"), model_trained_without_crisis=("pd_holdout", "mean"))
    t.loc["all"] = [len(ho), ho.default_12m.mean(), ho.pd.mean(), ho.pd_holdout.mean()]
    t.to_csv(OUT / "val_crisis_holdout.csv")
    print("\nCrisis hold-out (cohorts 2007-2009 removed from training):\n", t.round(4).to_string())
    print("macro coefficients without crisis:", m.params[pd_model.MACRO_FEATURES].round(4).to_dict(),
          "p:", m.pvalues[pd_model.MACRO_FEATURES].round(4).to_dict(),
          "| AUC on held-out crisis:", round(roc_auc_score(ho.default_12m.astype(int), ho.pd_holdout), 4))


def unemployment_evidence(panel):
    """Is the unemployment effect more than three crisis years? Compare two ways of measuring unemployment,
    each fitted with and without the 2007-2009 cohorts."""
    crisis = [2007, 2008, 2009]
    train = panel[panel["sample"] == "train"]
    ho = panel[panel.cohort.isin(crisis)]
    specs = {"national change only (first version)": (lambda d: d.assign(d_unemp_12m=d.d_unemp_national),
                                                      pd_model.LOAN_FEATURES + ["d_unemp_12m", "hpi_growth_12m"]),
             "state change + state level (current)": (lambda d: d, ALL)}
    rows = []
    for name, (prep_df, cols) in specs.items():
        for label, tr in (("trained with the crisis", train), ("trained without 2007-09", train[~train.cohort.isin(crisis)])):
            m = pd_model.fit(prep_df(tr), cols)
            p = pd_model.predict(m, prep_df(ho))
            rows.append({"unemployment_measure": name, "fit": label,
                         "change_coef": m.params["d_unemp_12m"], "change_p": m.pvalues["d_unemp_12m"],
                         "level_coef": m.params.get("unemp_level", np.nan), "level_p": m.pvalues.get("unemp_level", np.nan),
                         "hpi_coef": m.params["hpi_growth_12m"], "hpi_p": m.pvalues["hpi_growth_12m"],
                         "crisis_predicted": p.mean(), "crisis_actual": ho.default_12m.mean(),
                         "crisis_auc": roc_auc_score(ho.default_12m.astype(int), p)})
    t = pd.DataFrame(rows)
    t.to_csv(OUT / "val_unemployment_evidence.csv", index=False)
    print("\nUnemployment evidence, with and without the crisis in training:\n", t.round(4).to_string(index=False))


def stability(panel, book):
    train, test = panel[panel["sample"] == "train"], panel[panel["sample"] == "test"]
    rows = [{"variable": "PD score", "train_vs_test": psi(train.pd, test.pd), "train_vs_book_2025": np.nan}]
    for label, col in (("current LTV", "cur_ltv"), ("credit score", "credit_score"), ("loan age", "loan_age")):
        rows.append({"variable": label, "train_vs_test": psi(train[col].astype(float), test[col].astype(float)),
                     "train_vs_book_2025": psi(train[col].astype(float), book[col].astype(float)),
                     "train_mean": train[col].mean(), "test_mean": test[col].mean(), "book_mean": book[col].mean()})
    t = pd.DataFrame(rows)
    t.to_csv(OUT / "val_population_stability.csv", index=False)
    print("\nPopulation stability index:\n", t.round(3).to_string(index=False))
    print(f"share of book with current LTV below the training 1st percentile ({train.cur_ltv.quantile(0.01):.1f}): "
          f"{(book.cur_ltv < train.cur_ltv.quantile(0.01)).mean():.1%}")


def sensitivity(prep, book):
    models, annual, lr = prep["models"], prep["annual"], prep["long_run_hpi"]
    lr_gap = prep["long_run_unemp"] - prep["hist"].unemployment[SNAPSHOT_YEAR]

    def run(label, tweak_models=None, tweak_path=None, long_run=lr):
        out = {"change": label}
        for scen in ("baseline", "severely_adverse"):
            path = make_path(annual[scen], SNAPSHOT_YEAR + 1, 30, long_run, lr_gap)
            if tweak_path and scen == "severely_adverse":
                tweak_path(path)
            m = copy.deepcopy(models)
            if tweak_models:
                tweak_models(m)
            out[f"{scen}_pct"] = 100 * project(book, path, m)["loss"].sum() / book.upb.sum()
        return out

    def pd_shift(delta, key=None):
        def f(m):
            for name in ("with_status", "no_status"):
                m["pd"][name][key or "const"] += delta
        return f

    def set_prepay(k):
        def f(m):
            m["prepay"] = m["prepay"] * k
        return f

    def hpi_shock(path):
        path.iloc[0, path.columns.get_loc("hpi_growth")] -= 10

    def unemp_shock(path):
        path.iloc[0, path.columns.get_loc("d_unemp")] += 1
        path.iloc[1:3, path.columns.get_loc("unemp_gap")] += 1      # the level stays 1 point higher for the rest of the scenario

    rows = [run("as built"),
            run("house prices fall 10 points more in 2026 (stress only)", tweak_path=hpi_shock),
            run("unemployment rises 1 point more in 2026 (stress only)", tweak_path=unemp_shock),
            run("long-run house price growth 3% instead of 5.5%", long_run=3.0),
            run("prepayment halved", set_prepay(0.5)),
            run("prepayment 50% higher", set_prepay(1.5)),
            run("PD odds 25% higher", pd_shift(float(np.log(1.25)))),
            run("PD model from 2005-15 only (not re-estimated on recent years)", lambda m: m.update(pd=copy.deepcopy(prep["models_dev"]["pd"]))),
            run("LGD never below 5% (the average seen for LTV under 40)", lambda m: m["lgd"].update(lgd_floor=0.05)),
            run("LGD 50% higher", lambda m: m["lgd"].update(lgd_mult=1.5)),
            run("LGD 10% lower (removes the test-sample bias)", lambda m: m["lgd"].update(lgd_mult=0.9))]
    t = pd.DataFrame(rows)
    for scen in ("baseline", "severely_adverse"):
        t[f"{scen}_change_pct"] = 100 * (t[f"{scen}_pct"] / t[f"{scen}_pct"].iloc[0] - 1)
    t["stress_multiple"] = t.severely_adverse_pct / t.baseline_pct
    t.to_csv(OUT / "val_sensitivity.csv", index=False)
    print("\nSensitivity of lifetime expected loss (% of balance):\n", t.round(3).to_string(index=False))


def main():
    con = duckdb.connect(str(ROOT / "data/processed/ecl.duckdb"))
    pj = json.load(open(OUT / "pd_model.json"))
    pd_model.DTI_FILL = pj["dti_fill"]
    panel = con.execute("SELECT * FROM pd_panel WHERE credit_score IS NOT NULL AND cur_ltv IS NOT NULL").df()
    panel["sample"] = np.where(panel.cohort.isin(pd_model.TRAIN), "train",
                               np.where(panel.cohort.isin(pd_model.COVID), "covid", "test"))
    X = pd_model.features(panel)[ALL]
    panel["pd"] = 1 / (1 + np.exp(-(pj["development"]["const"] + sum(pj["development"][c] * X[c] for c in ALL))))
    prep = prepare(con)
    book = con.execute(snapshot_sql(f"year(p.period) = {SNAPSHOT_YEAR}")).df()
    book["cur_ltv"] = 100 * book.upb / book.value_now
    sa = prep["annual"]["severely_adverse"].loc[SNAPSHOT_YEAR + 1]
    ba = prep["annual"]["baseline"].loc[SNAPSHOT_YEAR + 1]
    challenger(panel, book, {"d_unemp": float(sa.d_unemp), "hpi_growth": float(sa.hpi_growth)},
               {"d_unemp": float(ba.d_unemp), "hpi_growth": float(ba.hpi_growth)})
    crisis_holdout(panel)
    unemployment_evidence(panel)
    stability(panel, book)
    sensitivity(prep, book)


if __name__ == "__main__":
    main()
