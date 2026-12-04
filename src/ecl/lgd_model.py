"""Stage 3: loss given default (two-part model) and the EAD rule.

LGD = P(loan is liquidated | default)  x  E[loss share | liquidated]

Usage:  python -m ecl.lgd_model      (run ecl.pd_model first: it creates the macro tables)
Writes outputs/lgd_*.csv, outputs/ead_check.csv and outputs/lgd_model.json
"""
import json
from pathlib import Path

import duckdb
import numpy as np
import pandas as pd
import statsmodels.api as sm
from sklearn.metrics import roc_auc_score

ROOT = Path(__file__).resolve().parents[2]
OUT = ROOT / "outputs"

# Defaults up to 2017 have had 8+ years to work out. Later ones are not finished, and 2020-21 are payment holidays.
DEV_YEARS = range(2005, 2018)
TRAIN_YEARS = range(2005, 2012)
SEVERITY_CAP = 1.5
# States where a foreclosure must go through a court (slower, costlier). Commonly cited list.
JUDICIAL = {"CT", "DE", "FL", "HI", "IL", "IN", "IA", "KS", "KY", "LA", "ME", "NJ", "NM", "NY",
            "ND", "OH", "OK", "PA", "SC", "SD", "VT", "WI"}
LTV_FLOOR = 20   # 99.5% of defaults had a higher LTV; below this the model is not allowed to extrapolate
FEATURES = ["cur_ltv_10", "ltv_below_80", "hpi_growth_24m", "has_mi", "log_upb", "judicial", "investor", "condo", "fico_100"]


def features(df):
    X = pd.DataFrame(index=df.index)
    X["cur_ltv_10"] = df.cur_ltv_at_default.clip(LTV_FLOOR, 200) / 10
    # extra slope below 80 LTV: a borrower with real equity can sell and repay, so loss falls faster than a straight line
    X["ltv_below_80"] = (80 - df.cur_ltv_at_default.clip(LTV_FLOOR, 200)).clip(lower=0) / 10
    X["hpi_growth_24m"] = df.hpi_growth_24m
    X["has_mi"] = df.has_mi.astype(float)
    X["log_upb"] = np.log(df.upb_at_default.clip(lower=10_000))
    X["judicial"] = df.state.isin(JUDICIAL).astype(float)
    X["investor"] = (df.occupancy == "I").astype(float)
    X["condo"] = (df.property_type == "CO").astype(float)
    X["fico_100"] = df.credit_score.clip(500, 850) / 100
    return X.astype("float64")


def design(df):
    return sm.add_constant(features(df)[FEATURES], has_constant="add")


def expected_lgd(m_liq, m_sev, df):
    p = m_liq.predict(design(df))
    s = m_sev.predict(design(df)).clip(0, SEVERITY_CAP)
    return p, s, p * s


def main():
    con = duckdb.connect(str(ROOT / "data/processed/ecl.duckdb"))
    con.execute((ROOT / "sql/05_lgd_sample.sql").read_text())
    OUT.mkdir(exist_ok=True)

    ead = con.execute("SELECT * FROM ead_check").df()
    ead.to_csv(OUT / "ead_check.csv", index=False)
    tot = con.execute("""SELECT SUM(e.upb_at_start)/SUM(p.upb), COUNT(*), AVG((e.upb_at_start > p.upb * 1.001)::INT)
                         FROM pd_panel p JOIN default_episode e ON e.loan_id = p.loan_id AND e.start_period = p.next_episode_start
                         WHERE p.default_12m""").fetchone()
    print(f"EAD: balance at default / balance at snapshot = {tot[0]:.4f} over {tot[1]:,} defaults; "
          f"share where balance grew {tot[2]:.2%}")

    all_df = con.execute("SELECT * FROM lgd_sample").df()
    print("\nHow default episodes ended, by the year the episode started:")
    grp = pd.cut(all_df.default_year, [2004, 2011, 2017, 2019, 2021, 2026],
                 labels=["2005-11", "2012-17", "2018-19", "2020-21", "2022-26"])
    print(pd.crosstab(grp, all_df.outcome, normalize="index").round(3).assign(n=grp.value_counts()).to_string())

    df = all_df[all_df.default_year.isin(DEV_YEARS)].copy()
    n0 = len(df)
    df = df[df.outcome != "repurchased"]
    n1 = len(df)
    df = df[~((df.outcome == "liquidated") & df.actual_loss.isna())]
    n2 = len(df)
    df = df[df.credit_score.notna() & df.cur_ltv_at_default.notna() & df.hpi_growth_24m.notna()]
    print(f"\nDevelopment sample: {n0:,} default episodes 2005-17; minus {n0 - n1:,} repurchased; minus {n1 - n2:,} liquidated "
          f"with no loss figure; minus {n2 - len(df):,} missing inputs = {len(df):,}")

    df["liq"] = (df.outcome == "liquidated").astype(float)
    df["severity"] = df.severity_raw.clip(0, SEVERITY_CAP)
    df["realised_lgd"] = np.where(df.liq == 1, df.severity, 0.0)
    df["sample"] = np.where(df.default_year.isin(TRAIN_YEARS), "train", "test")
    liqd = df[df.liq == 1]
    print(f"capped at 0: {(liqd.severity_raw < 0).mean():.2%} of liquidations; capped at {SEVERITY_CAP}: "
          f"{(liqd.severity_raw > SEVERITY_CAP).mean():.2%}")
    jud = liqd.groupby(liqd.state.isin(JUDICIAL)).agg(n=("liq", "size"), median_months=("months_to_resolution", "median"),
                                                     mean_severity=("severity", "mean"))
    print("\nJudicial vs non-judicial states (liquidated loans):\n", jud.round(3).to_string())

    train = df[df["sample"] == "train"]
    cl = lambda d: {"cov_type": "cluster", "cov_kwds": {"groups": d.default_year.to_numpy()}}
    m_liq = sm.Logit(train.liq, design(train)).fit(disp=0, **cl(train))
    tl = train[train.liq == 1]
    m_sev = sm.OLS(tl.severity, design(tl)).fit(**cl(tl))

    coef = pd.DataFrame({"liq_coef": m_liq.params, "liq_p": m_liq.pvalues, "liq_odds_ratio": np.exp(m_liq.params),
                         "sev_coef": m_sev.params, "sev_p": m_sev.pvalues})
    coef.to_csv(OUT / "lgd_coefficients.csv")
    print("\nCoefficients (train: defaults 2005-2011):\n", coef.round(4).to_string())

    df["p_liq"], df["sev_hat"], df["lgd_hat"] = expected_lgd(m_liq, m_sev, df)
    rows = []
    for name, d in (("train 2005-11", df[df["sample"] == "train"]), ("test 2012-17", df[df["sample"] == "test"])):
        l = d[d.liq == 1]
        rows.append({"sample": name, "defaults": len(d), "liq_rate": d.liq.mean(), "liq_rate_pred": d.p_liq.mean(),
                     "liq_auc": roc_auc_score(d.liq, d.p_liq),
                     "severity": l.severity.mean(), "severity_pred": l.sev_hat.mean(),
                     "severity_r2": 1 - ((l.severity - l.sev_hat) ** 2).sum() / ((l.severity - l.severity.mean()) ** 2).sum(),
                     "severity_mae": (l.severity - l.sev_hat).abs().mean(),
                     "lgd": d.realised_lgd.mean(), "lgd_pred": d.lgd_hat.mean(),
                     "lgd_balance_weighted": (d.realised_lgd * d.upb_at_default).sum() / d.upb_at_default.sum(),
                     "lgd_pred_balance_weighted": (d.lgd_hat * d.upb_at_default).sum() / d.upb_at_default.sum()})
    perf = pd.DataFrame(rows)
    perf.to_csv(OUT / "lgd_performance.csv", index=False)
    print("\n", perf.round(4).T.to_string())

    by_year = df.groupby(["default_year", "sample"]).agg(
        defaults=("liq", "size"), liq_rate=("liq", "mean"), liq_pred=("p_liq", "mean"),
        lgd=("realised_lgd", "mean"), lgd_pred=("lgd_hat", "mean"), hpi_growth_24m=("hpi_growth_24m", "mean"),
        cur_ltv=("cur_ltv_at_default", "mean")).reset_index()
    sev_y = df[df.liq == 1].groupby("default_year").agg(severity=("severity", "mean"), severity_pred=("sev_hat", "mean"))
    by_year = by_year.merge(sev_y, on="default_year")
    by_year.to_csv(OUT / "lgd_by_default_year.csv", index=False)
    print("\nBy default year:\n", by_year.round(3).to_string(index=False))

    df["ltv_band"] = pd.cut(df.cur_ltv_at_default, [0, 40, 60, 80, 100, 120, 1000], labels=["<=40", "40-60", "60-80", "80-100", "100-120", ">120"])
    band = df.groupby(["sample", "ltv_band"], observed=True).agg(defaults=("liq", "size"), liq_rate=("liq", "mean"), liq_pred=("p_liq", "mean"),
                                                    lgd=("realised_lgd", "mean"), lgd_pred=("lgd_hat", "mean"))
    band.to_csv(OUT / "lgd_by_ltv_band.csv")
    print("\nBy current LTV at default (all development years):\n", band.round(3).to_string())

    json.dump({"features": FEATURES, "severity_cap": SEVERITY_CAP, "judicial_states": sorted(JUDICIAL),
               "ead_factor_12m": tot[0], "liquidation": m_liq.params.to_dict(), "severity": m_sev.params.to_dict()},
              open(OUT / "lgd_model.json", "w"), indent=2)


if __name__ == "__main__":
    main()
