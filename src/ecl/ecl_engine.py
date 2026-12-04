"""Stage 4: lifetime expected credit loss under the Fed 2026 scenarios.

For every performing loan on the books in December 2025, year by year:
    expected loss(year) = P(still alive at start) x PD(year) x LGD(year) x EAD(year)
Years 2026-2028 follow the Fed scenario; later years revert to long-run averages (CECL practice).

Usage:  python -m ecl.ecl_engine     (run ecl.pd_model and ecl.lgd_model first)
Writes outputs/ecl_*.csv
"""
import json
from pathlib import Path

import duckdb
import numpy as np
import pandas as pd

from . import pd_model
from .lgd_model import JUDICIAL, LTV_FLOOR
from .macro import fed_scenarios

ROOT = Path(__file__).resolve().parents[2]
OUT = ROOT / "outputs"
SNAPSHOT_YEAR = 2025
NODELQ = [f for f in pd_model.LOAN_FEATURES if f not in ("delq_30", "delq_60")] + pd_model.MACRO_FEATURES
INCENTIVE_BINS = [-np.inf, -2, -1, 0, 1, 2, np.inf]      # loan rate minus market mortgage rate, in points


def snapshot_sql(where):
    """Loans in the healthy book at a December snapshot (never defaulted, or cured), with today's estimated house value."""
    return f"""
    SELECT p.loan_id, year(p.period) AS cohort, p.period AS snap_date, o.vintage, o.state, p.upb, p.months_delq,
           p.loan_age, p.modified, p.current_rate, o.orig_term, o.credit_score, o.dti, o.occupancy, o.loan_purpose,
           o.num_borrowers, o.property_type, COALESCE(o.mi_pct, 0) > 0 AS has_mi, p.prior_default, p.next_episode_start,
           (o.orig_upb / (o.ltv / 100.0)) * COALESCE(h1.hpi / h0.hpi, u1.hpi / u0.hpi) AS value_now,
           COALESCE(su.unemployment, u1.unemployment) AS unemp_level,
           lo.last_period, lo.final_zb_code, e.outcome AS episode_outcome, e.actual_loss AS episode_loss
    FROM perf_state p JOIN orig o USING (loan_id) JOIN loan_outcome lo USING (loan_id)
    LEFT JOIN default_episode e ON e.loan_id = p.loan_id AND e.start_period = p.next_episode_start
    LEFT JOIN state_hpi h0 ON h0.state = o.state AND h0.year = year(o.first_payment_date) AND h0.q = quarter(o.first_payment_date)
    LEFT JOIN state_hpi h1 ON h1.state = o.state AND h1.year = year(p.period) AND h1.q = 4
    LEFT JOIN us_macro  u0 ON u0.year = year(o.first_payment_date) AND u0.q = quarter(o.first_payment_date)
    LEFT JOIN us_macro  u1 ON u1.year = year(p.period) AND u1.q = 4
    LEFT JOIN state_unemp su ON su.state = o.state AND su.year = year(p.period)
    WHERE month(p.period) = 12 AND {where}
      AND p.zb_code IS NULL AND NOT p.is_reo AND COALESCE(p.months_delq, 0) < 3 AND p.upb > 0
      AND NOT p.in_episode
      AND o.credit_score IS NOT NULL AND o.ltv IS NOT NULL"""


def annual_macro(fed):
    """Year-end unemployment and house prices, and the year's average mortgage rate, for history and each scenario."""
    fed = fed.assign(year=fed.quarter.dt.year, q=fed.quarter.dt.quarter)
    hist = fed[fed.scenario == "history"]
    out = {}
    for name in ("history", "baseline", "severely_adverse"):
        d = hist if name == "history" else pd.concat([hist, fed[fed.scenario == name]])
        q4 = d[d.q == 4].set_index("year")
        a = pd.DataFrame({"unemployment": q4.unemployment, "hpi": q4.hpi,
                          "mortgage_rate": d.groupby("year").mortgage_rate.mean()})
        a["d_unemp"] = a.unemployment.diff()
        a["hpi_growth"] = 100 * a.hpi.pct_change()
        out[name] = a.dropna()
    return out


def make_path(annual, first_year, n_years, long_run_hpi, long_run_unemp_gap=0.0):
    """Macro inputs for each projection year; after the data runs out, revert to long-run values.

    unemp_gap = how far unemployment at the START of the year is from its level at the snapshot. Each loan's own
    state rate at the snapshot plus this gap is its unemployment level for that year. After the scenario ends the
    gap jumps to long_run_unemp_gap (long-run average rate minus the rate at the snapshot).
    """
    rows, gap = [], 0.0
    for k in range(n_years + 2):                       # two extra years feed the LGD house-price window
        y = first_year + k
        if y in annual.index:
            rows.append({**annual.loc[y, ["d_unemp", "hpi_growth", "mortgage_rate"]].to_dict(), "unemp_gap": gap})
            gap += float(annual.loc[y, "d_unemp"])
        else:
            rows.append({"d_unemp": 0.0, "hpi_growth": long_run_hpi, "mortgage_rate": rows[-1]["mortgage_rate"],
                         "unemp_gap": long_run_unemp_gap})
    return pd.DataFrame(rows, index=range(first_year, first_year + n_years + 2))


def _logit(params, X):
    z = params["const"] + sum(params[c] * X[c] for c in params if c != "const")
    return 1 / (1 + np.exp(-z))


def project(loans, path, models, n_years=None):
    """Expected defaults and losses per loan per year. Returns dict of (loans x years) arrays."""
    pdm, lgdm, prepay = models["pd"], models["lgd"], models["prepay"]
    n = len(loans)
    B = loans.upb.to_numpy(float)
    V = loans.value_now.to_numpy(float)
    age = loans.loan_age.to_numpy(float)
    rem = np.maximum(loans.orig_term.to_numpy(float) - age, 12)
    r = loans.current_rate.to_numpy(float) / 1200
    S = np.ones(n)
    T = int(n_years or np.ceil(rem.max() / 12))
    static = pd_model.features(loans.assign(cur_ltv=100.0, d_unemp_12m=0.0, hpi_growth_12m=0.0))
    unemp0 = loans.unemp_level.to_numpy(float)
    judicial = loans.state.isin(JUDICIAL).to_numpy(float)
    condo = (loans.property_type == "CO").to_numpy(float)
    has_mi = loans.has_mi.to_numpy(float)
    res = {k: np.zeros((n, T)) for k in ("default", "loss", "ead", "pd", "lgd", "alive")}
    years = list(path.index)
    for t in range(T):
        g, g1, g2 = (path.hpi_growth.iloc[min(t + k, len(path) - 1)] / 100 for k in (0, 1, 2))
        row = path.iloc[min(t, len(path) - 1)]
        active = rem > 0
        X = static.copy()
        ltv = 100 * B / V
        X["cur_ltv_10"] = np.clip(ltv, 10, 200) / 10
        X["underwater"] = (ltv > 100).astype(float)
        X["log_age"] = np.log1p(age)
        X["d_unemp_12m"], X["hpi_growth_12m"] = row.d_unemp, row.hpi_growth
        X["unemp_level"] = unemp0 + row.unemp_gap
        # year 1 knows whether the loan is 30/60 days late today; later years cannot, so they use the model without it
        pd_t = _logit(pdm["with_status"] if t == 0 else pdm["no_status"], X)
        incentive = loans.current_rate.to_numpy(float) - row.mortgage_rate
        cpr = prepay[np.digitize(incentive, INCENTIVE_BINS[1:-1])]
        ead = pdm["ead_factor"] * B
        V_end = V * (1 + g)
        ltv_d = np.clip(100 * ead / V_end, LTV_FLOOR, 200)
        L = pd.DataFrame({"cur_ltv_10": ltv_d / 10, "ltv_below_80": np.clip(80 - ltv_d, 0, None) / 10,
                          "hpi_growth_24m": 100 * ((1 + g1) * (1 + g2) - 1), "has_mi": has_mi,
                          "log_upb": np.log(np.maximum(ead, 10_000)), "judicial": judicial,
                          "investor": static["investor"], "condo": condo, "fico_100": static["fico_100"]})
        sev = lgdm["severity"]["const"] + sum(lgdm["severity"][c] * L[c] for c in lgdm["features"])
        lgd = _logit(lgdm["liquidation"], L) * np.clip(sev, 0, lgdm["severity_cap"])
        lgd = np.maximum(lgd * lgdm.get("lgd_mult", 1.0), lgdm.get("lgd_floor", 0.0))      # hooks for sensitivity tests
        d = S * pd_t * active
        res["alive"][:, t], res["pd"][:, t], res["lgd"][:, t] = S * active, pd_t, lgd
        res["default"][:, t], res["ead"][:, t], res["loss"][:, t] = d, d * ead, d * lgd * ead
        S = S * (1 - pd_t) * (1 - cpr)
        # scheduled balance after 12 more payments
        with np.errstate(divide="ignore", invalid="ignore"):
            f = np.where(r > 0, ((1 + r) ** rem - (1 + r) ** 12) / np.maximum((1 + r) ** rem - 1, 1e-12),
                         (rem - 12) / np.maximum(rem, 1))
        B = np.where(rem > 12, B * f, 0.0)
        V, rem, age = V_end, np.maximum(rem - 12, 0), age + 12
    res["alive_end"] = S
    return res


def summarise(loans, res, label):
    bal = loans.upb.sum()
    y3 = slice(0, 3)
    return {"scenario": label, "loans": len(loans), "balance_usd_m": bal / 1e6,
            "lifetime_ecl_usd_m": res["loss"].sum() / 1e6, "lifetime_ecl_pct": 100 * res["loss"].sum() / bal,
            "ecl_12m_pct": 100 * res["loss"][:, 0].sum() / bal,
            "ecl_3y_pct": 100 * res["loss"][:, y3].sum() / bal,
            "default_rate_3y_pct": 100 * res["default"][:, y3].sum() / len(loans),
            "lgd_3y_pct": 100 * res["loss"][:, y3].sum() / res["ead"][:, y3].sum(),
            "peak_year_loss_pct": 100 * res["loss"].sum(axis=0).max() / bal,
            "peak_year": int(res["loss"].sum(axis=0).argmax()) + 1}


def prepare(con):
    """Everything the projection needs: the fitted models, the prepayment table and the macro history."""
    OUT.mkdir(exist_ok=True)
    pj = json.load(open(OUT / "pd_model.json"))
    lj = json.load(open(OUT / "lgd_model.json"))
    pd_model.DTI_FILL = pj["dti_fill"]
    annual = annual_macro(fed_scenarios())
    hist = annual["history"]
    long_run_hpi = float(hist.hpi_growth.mean())
    long_run_unemp = float(hist.unemployment.mean())
    print(f"long-run averages {hist.index.min()}-{hist.index.max()}: house price growth {long_run_hpi:.2f}% a year, "
          f"unemployment {long_run_unemp:.2f}%")

    # --- PD model for years 2+: same as Stage 2 but without today's delinquency status
    panel = con.execute("SELECT * FROM pd_panel WHERE credit_score IS NOT NULL AND cur_ltv IS NOT NULL").df()
    train = panel[panel.cohort.isin(pd_model.TRAIN)]
    m2 = pd_model.fit(train, NODELQ)
    test = panel[~panel.cohort.isin(pd_model.TRAIN) & ~panel.cohort.isin(pd_model.COVID)]
    p2 = pd_model.predict(m2, test)
    d2 = pd_model.discrimination(test.default_12m.astype(int), p2)
    print(f"no-status PD model, out-of-time: AUC {d2['auc']:.4f}, predicted {p2.mean():.4%} vs actual {test.default_12m.mean():.4%}")
    # Final versions for today's book: same models re-estimated on every non-COVID year, so the most recent
    # behaviour is included. The 2005-15 versions above stay as the ones tested on unseen years and used in back-tests.
    m2_final = pd_model.fit(panel[~panel.cohort.isin(pd_model.COVID)], NODELQ)
    pd.DataFrame({"coef": m2.params, "p": m2.pvalues, "coef_final": m2_final.params}).to_csv(OUT / "ecl_pd_no_status_coefficients.csv")

    # --- prepayment: share of performing loans paid off within 12 months, by rate incentive
    pp = con.execute(snapshot_sql("year(p.period) <= 2024")).df()
    end = pp.snap_date + pd.DateOffset(months=12)
    pp["prepaid"] = (pp.final_zb_code == "01") & (pp.last_period <= end) & ~(pp.next_episode_start <= end)
    pp["incentive"] = pp.current_rate - pp.cohort.add(1).map(hist.mortgage_rate)
    pp["bucket"] = np.digitize(pp.incentive, INCENTIVE_BINS[1:-1])
    ptab = pp.groupby("bucket").agg(loan_years=("prepaid", "size"), prepay_rate=("prepaid", "mean"))
    ptab.insert(0, "incentive_range", [f"{INCENTIVE_BINS[i]} to {INCENTIVE_BINS[i + 1]}" for i in ptab.index])
    ptab.to_csv(OUT / "ecl_prepayment_table.csv")
    print("\nPrepayment within 12 months by (loan rate - market rate):\n", ptab.round(4).to_string())
    prepay = ptab.prepay_rate.reindex(range(len(INCENTIVE_BINS) - 1)).ffill().bfill().to_numpy()
    models = {"pd": {"with_status": pj["all_ex_covid"], "no_status": m2_final.params.to_dict(), "ead_factor": lj["ead_factor_12m"]},
              "lgd": lj, "prepay": prepay}
    models_dev = {"pd": {"with_status": pj["development"], "no_status": m2.params.to_dict(), "ead_factor": lj["ead_factor_12m"]},
                  "lgd": lj, "prepay": prepay}
    return {"models": models, "models_dev": models_dev, "annual": annual, "hist": hist, "long_run_hpi": long_run_hpi, "pp": pp,
            "long_run_unemp": long_run_unemp}


def main():
    con = duckdb.connect(str(ROOT / "data/processed/ecl.duckdb"))
    prep = prepare(con)
    models, annual, hist, long_run_hpi, pp = (prep[k] for k in ("models", "annual", "hist", "long_run_hpi", "pp"))

    # --- back-test the whole engine: start from an old December, feed it what the economy actually did, compare 3 years
    rows = []
    for y0 in (2007, 2010, 2013, 2016):
        snap = pp[pp.cohort == y0].reset_index(drop=True)
        res = project(snap, make_path(hist, y0 + 1, 3, long_run_hpi, prep["long_run_unemp"] - hist.unemployment[y0]), prep["models_dev"], n_years=3)
        end3 = snap.snap_date + pd.DateOffset(months=36)
        dflt = snap.next_episode_start <= end3               # first new default episode inside the 3 years
        liq = dflt & (snap.episode_outcome == "liquidated")
        loss = snap.episode_loss.clip(lower=0).where(liq, 0.0)
        left = (snap.last_period <= end3) & (snap.final_zb_code == "01") & ~dflt
        rows.append({"start": f"Dec {y0}", "loans": len(snap),
                     "default_3y_actual_pct": 100 * dflt.mean(), "default_3y_model_pct": 100 * res["default"].sum() / len(snap),
                     "loss_3y_actual_pct": 100 * loss.sum() / snap.upb.sum(), "loss_3y_model_pct": 100 * res["loss"].sum() / snap.upb.sum(),
                     "liquidated_no_loss_figure": int((liq & snap.episode_loss.isna()).sum()),
                     "prepaid_3y_actual_pct": 100 * left.mean(),
                     "prepaid_3y_model_pct": 100 * (1 - res["alive_end"] - res["default"].sum(axis=1)).mean()})
    bt = pd.DataFrame(rows)
    bt.to_csv(OUT / "ecl_backtest.csv", index=False)
    print("\nEngine back-test, 3 years from each start, actual economy fed in:\n", bt.round(3).to_string(index=False))

    # --- the December 2025 book under the two Fed scenarios
    book = con.execute(snapshot_sql(f"year(p.period) = {SNAPSHOT_YEAR}")).df()
    excl = con.execute(f"""SELECT COUNT(*), SUM(upb) FROM perf_state
        WHERE period = DATE '{SNAPSHOT_YEAR}-12-01' AND zb_code IS NULL AND (in_episode OR COALESCE(months_delq, 3) >= 3 OR is_reo)""").fetchone()
    print(f"\nDecember {SNAPSHOT_YEAR} book: {len(book):,} performing loans, ${book.upb.sum() / 1e9:.2f} bn. "
          f"Left out: {excl[0]:,} loans (${excl[1] / 1e6:.0f} m) currently in default (not cured). "
          f"Cured loans back in the book: {int(book.prior_default.sum()):,} (${book.upb[book.prior_default].sum() / 1e6:.0f} m).")
    paths, summ, by_year, seg = {}, [], [], []
    book["ltv_now"] = 100 * book.upb / book.value_now
    book["ltv_band"] = pd.cut(book.ltv_now, [0, 40, 60, 80, 1000], labels=["<=40", "40-60", "60-80", ">80"]).astype(str)
    book["vintage_group"] = pd.cut(book.vintage, [2004, 2008, 2015, 2019], labels=["2005-08", "2009-15", "2016-19"]).astype(str)
    book["status"] = book.months_delq.map({0: "paying on time", 1: "30 days late", 2: "60 days late"})
    book["history"] = np.where(book.prior_default, "cured after an earlier default", "never defaulted")
    for name in ("baseline", "severely_adverse"):
        path = make_path(annual[name], SNAPSHOT_YEAR + 1, 30, long_run_hpi, prep["long_run_unemp"] - hist.unemployment[SNAPSHOT_YEAR])
        paths[name] = path.head(5).assign(scenario=name)
        res = project(book, path, models)
        summ.append(summarise(book, res, name))
        yl = res["loss"].sum(axis=0)
        by_year += [{"scenario": name, "year": SNAPSHOT_YEAR + 1 + t, "loss_usd_m": yl[t] / 1e6,
                     "loss_pct_of_start_balance": 100 * yl[t] / book.upb.sum(),
                     "expected_defaults": res["default"][:, t].sum(),
                     "avg_pd_pct": 100 * res["default"][:, t].sum() / max(res["alive"][:, t].sum(), 1e-9),
                     "avg_lgd_pct": 100 * res["loss"][:, t].sum() / max(res["ead"][:, t].sum(), 1e-9),
                     "share_alive_at_start_pct": 100 * res["alive"][:, t].mean()} for t in range(len(yl)) if t < 10]
        book[f"loss_{name}"] = res["loss"].sum(axis=1)
    for col in ("vintage_group", "ltv_band", "status", "history"):
        g = book.groupby(col).agg(loans=("upb", "size"), balance_usd_m=("upb", lambda s: s.sum() / 1e6),
                                  base=("loss_baseline", "sum"), adverse=("loss_severely_adverse", "sum"))
        g["ecl_baseline_pct"] = 100 * g.base / (g.balance_usd_m * 1e6)
        g["ecl_severely_adverse_pct"] = 100 * g.adverse / (g.balance_usd_m * 1e6)
        seg.append(g.drop(columns=["base", "adverse"]).reset_index().rename(columns={col: "segment"}).assign(by=col))
    summ, by_year, seg = pd.DataFrame(summ), pd.DataFrame(by_year), pd.concat(seg)
    pd.concat(paths.values()).to_csv(OUT / "ecl_scenario_paths.csv")
    summ.to_csv(OUT / "ecl_summary.csv", index=False)
    by_year.to_csv(OUT / "ecl_by_year.csv", index=False)
    seg.to_csv(OUT / "ecl_by_segment.csv", index=False)
    print("\nScenario inputs (first 5 years):\n", pd.concat(paths.values()).round(2).to_string())
    print("\nSummary:\n", summ.round(3).T.to_string())
    print("\nBy year (first 6):\n", by_year[by_year.year <= SNAPSHOT_YEAR + 6].round(3).to_string(index=False))
    print("\nBy segment:\n", seg.round(3).to_string(index=False))
    print("\nBook profile:\n", book[["credit_score", "ltv_now", "current_rate", "loan_age"]].describe().loc[["mean", "50%"]].round(2).to_string())


if __name__ == "__main__":
    main()
