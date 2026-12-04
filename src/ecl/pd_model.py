"""Stage 2: 12-month probability of default, conditional on a macro path.

Usage:  python -m ecl.pd_model      (needs data/processed/ecl.duckdb from ecl.ingest)
Writes outputs/pd_*.csv and outputs/pd_model.json
"""
import json
from pathlib import Path

import duckdb
import numpy as np
import pandas as pd
import statsmodels.api as sm
from sklearn.metrics import roc_auc_score, roc_curve

from .macro import fed_scenarios, state_hpi, state_unemployment

ROOT = Path(__file__).resolve().parents[2]
OUT = ROOT / "outputs"

# Cohort = December snapshot year; its outcome window is the following calendar year.
TRAIN = range(2005, 2016)             # outcomes 2006-2016: contains the whole housing crisis
COVID = (2019, 2020)                  # outcome windows 2020 and 2021: payment-holiday "defaults"
LOAN_FEATURES = ["fico_100", "cur_ltv_10", "underwater", "dti_10", "dti_missing", "log_age",
                 "delq_30", "delq_60", "prior_default", "modified", "investor", "cash_out", "single_borrower"]
# Unemployment enters twice, both at state level: where it stands at the snapshot, and how it moves over the outcome year.
MACRO_FEATURES = ["d_unemp_12m", "unemp_level", "hpi_growth_12m"]


def build_panel(con):
    hpi = state_hpi()
    hpi = pd.DataFrame({"state": hpi.state, "year": hpi.quarter.dt.year, "q": hpi.quarter.dt.quarter, "hpi": hpi.hpi})
    us = fed_scenarios().query("scenario == 'history'")
    us = pd.DataFrame({"year": us.quarter.dt.year, "q": us.quarter.dt.quarter,
                       "unemployment": us.unemployment, "hpi": us.hpi})   # national history
    con.execute("CREATE OR REPLACE TABLE state_hpi AS SELECT * FROM hpi")
    su = state_unemployment()
    con.execute("CREATE OR REPLACE TABLE us_macro AS SELECT * FROM us")
    con.execute("CREATE OR REPLACE TABLE state_unemp AS SELECT * FROM su")
    con.execute((ROOT / "sql/04_pd_panel.sql").read_text())


def features(df):
    """Model inputs. Transforms are kept simple enough to explain line by line."""
    X = pd.DataFrame(index=df.index)
    X["fico_100"] = df.credit_score.clip(500, 850) / 100
    X["cur_ltv_10"] = df.cur_ltv.clip(10, 200) / 10
    X["underwater"] = (df.cur_ltv > 100).astype(float)          # owes more than the house is worth
    X["dti_missing"] = df.dti.isna().astype(float)
    X["dti_10"] = df.dti.fillna(DTI_FILL).clip(0, 65) / 10
    X["log_age"] = np.log1p(df.loan_age.clip(lower=0))
    X["delq_30"] = (df.months_delq == 1).astype(float)
    X["delq_60"] = (df.months_delq == 2).astype(float)
    X["prior_default"] = df.prior_default.astype(float)     # defaulted before and has since cured
    X["modified"] = df.modified.astype(float)
    X["investor"] = (df.occupancy == "I").astype(float)
    X["cash_out"] = (df.loan_purpose == "C").astype(float)
    X["single_borrower"] = df.num_borrowers.eq(1).fillna(False).astype(float)   # 248 loans with unknown count -> not single
    X["d_unemp_12m"] = df.d_unemp_12m
    X["unemp_level"] = df.unemp_level
    X["hpi_growth_12m"] = df.hpi_growth_12m
    return X.astype("float64")   # DuckDB hands back nullable columns; statsmodels needs plain floats


DTI_FILL = 35.0   # overwritten in main() with the training-sample median


def fit(df, cols):
    X = sm.add_constant(features(df)[cols])
    # Loans in the same year share the same economy, so errors are clustered by cohort;
    # otherwise the macro coefficients would look far more certain than ~11 years of data allow.
    return sm.Logit(df.default_12m.astype(float), X).fit(
        disp=0, cov_type="cluster", cov_kwds={"groups": df.cohort.to_numpy()})


def predict(model, df):
    cols = [c for c in model.params.index if c != "const"]
    return model.predict(sm.add_constant(features(df)[cols], has_constant="add"))


def discrimination(y, p):
    auc = roc_auc_score(y, p)
    fpr, tpr, _ = roc_curve(y, p)
    return {"n": len(y), "defaults": int(y.sum()), "auc": auc, "gini": 2 * auc - 1, "ks": float((tpr - fpr).max())}


def main():
    global DTI_FILL
    con = duckdb.connect(str(ROOT / "data/processed/ecl.duckdb"))
    build_panel(con)
    raw_n = con.execute("SELECT COUNT(*) FROM pd_panel").fetchone()[0]
    df = con.execute("SELECT * FROM pd_panel WHERE credit_score IS NOT NULL AND cur_ltv IS NOT NULL").df()
    print(f"panel rows {raw_n:,}; dropped for missing score/LTV {raw_n - len(df):,}; "
          f"national-HPI fallback {df.used_national_hpi.mean():.2%}; national-unemployment fallback {df.used_national_unemp.mean():.2%}")

    df["sample"] = np.where(df.cohort.isin(TRAIN), "train", np.where(df.cohort.isin(COVID), "covid", "test"))
    train, test = df[df["sample"] == "train"], df[df["sample"] == "test"]
    DTI_FILL = float(train.dti.median())
    y = lambda d: d.default_12m.astype(int)

    m_full = fit(train, LOAN_FEATURES + MACRO_FEATURES)
    m_nomacro = fit(train, LOAN_FEATURES)
    df["pd"] = predict(m_full, df)
    df["pd_nomacro"] = predict(m_nomacro, df)

    OUT.mkdir(exist_ok=True)
    coef = pd.DataFrame({"coef": m_full.params, "se_clustered": m_full.bse, "z": m_full.tvalues,
                         "p": m_full.pvalues, "odds_ratio": np.exp(m_full.params)})
    coef.to_csv(OUT / "pd_coefficients.csv")
    print("\nDevelopment model (cohorts 2005-2015):\n", coef.round(4).to_string())

    rows = []
    for name, d in (("train 2005-15", df[df["sample"] == "train"]), ("test (out-of-time, ex-COVID)", df[df["sample"] == "test"]),
                    ("covid 2019-20", df[df["sample"] == "covid"])):
        rows.append({"sample": name, **discrimination(y(d), d["pd"]),
                     "actual_rate": y(d).mean(), "predicted_rate": d["pd"].mean()})
    disc = pd.DataFrame(rows)
    disc.to_csv(OUT / "pd_discrimination.csv", index=False)
    print("\n", disc.round(4).to_string(index=False))

    by_cohort = df.groupby(["cohort", "sample"]).agg(
        loans=("pd", "size"), actual=("default_12m", "mean"), predicted=("pd", "mean"),
        predicted_no_macro=("pd_nomacro", "mean"), d_unemp=("d_unemp_12m", "mean"), unemp_level=("unemp_level", "mean"),
        hpi_growth=("hpi_growth_12m", "mean")).reset_index()
    by_cohort["ratio_pred_to_actual"] = by_cohort.predicted / by_cohort.actual
    by_cohort.to_csv(OUT / "pd_calibration_by_cohort.csv", index=False)
    print("\nCalibration by cohort:\n", by_cohort.round(4).to_string(index=False))

    t = df[df["sample"] == "test"].copy()
    t["decile"] = pd.qcut(t["pd"].rank(method="first"), 10, labels=False) + 1
    dec = t.groupby("decile").agg(loans=("pd", "size"), actual=("default_12m", "mean"), predicted=("pd", "mean"))
    dec.to_csv(OUT / "pd_calibration_by_decile_test.csv")
    print("\nOut-of-time calibration by risk decile:\n", dec.round(4).to_string())

    # Sensitivity: what the COVID cohorts do to the coefficients if they are left in.
    ex = fit(df[df["sample"] != "covid"], LOAN_FEATURES + MACRO_FEATURES)
    inc = fit(df, LOAN_FEATURES + MACRO_FEATURES)
    sens = pd.DataFrame({"dev_2005_15": m_full.params, "all_ex_covid": ex.params, "all_incl_covid": inc.params})
    sens.to_csv(OUT / "pd_coefficient_stability.csv")
    print("\nCoefficient stability:\n", sens.round(4).to_string())

    json.dump({"features": LOAN_FEATURES + MACRO_FEATURES, "dti_fill": DTI_FILL,
               "development": m_full.params.to_dict(), "all_ex_covid": ex.params.to_dict()},
              open(OUT / "pd_model.json", "w"), indent=2)


if __name__ == "__main__":
    main()
