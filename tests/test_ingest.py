"""Pipeline checks on six hand-built loans whose correct outcome is known in advance.

The fixture is SYNTHETIC: it only mimics the Freddie Mac file layout so the
default logic can be tested. No number from it belongs in any result.
"""
from datetime import date

import pytest

from ecl.ingest import quality_report, run
from ecl.schema import ORIG_COLS, SVCG_COLS


def _ym(start, k):
    y, m = divmod(start[0] * 12 + start[1] - 1 + k, 12)
    return f"{y}{m + 1:02d}"


def _orig(loan_id, first_pay, score="720"):
    r = dict.fromkeys(ORIG_COLS, "")
    r.update(credit_score=score, first_payment_date=_ym(first_pay, 0), mi_pct="0", num_units="1",
             occupancy="P", cltv="80", dti="35", orig_upb="200000", ltv="80", orig_rate="6.25",
             channel="R", amortization_type="FRM", state="CA", property_type="SF", loan_id=loan_id,
             loan_purpose="P", orig_term="360", num_borrowers="2", first_time_buyer="N")
    return "|".join(r[c] for c in ORIG_COLS)


def _svcg(loan_id, first_pay, statuses, zb=None):
    """statuses[k] is the delinquency status at loan age k; zb = (code, extra fields) on the last row."""
    rows = []
    for age, st in enumerate(statuses):
        r = dict.fromkeys(SVCG_COLS, "")
        r.update(loan_id=loan_id, period=_ym(first_pay, age), upb=str(200000 - 500 * age),
                 delq_status=st, loan_age=str(age), current_rate="6.25")
        if zb and age == len(statuses) - 1:
            r.update(upb="0", zb_code=zb[0], zb_date=r["period"], **zb[1])
        rows.append("|".join(r[c] for c in SVCG_COLS))
    return rows


@pytest.fixture(scope="module")
def con(tmp_path_factory):
    raw = tmp_path_factory.mktemp("raw")
    out = tmp_path_factory.mktemp("out")
    v07, v15 = (2007, 3), (2015, 3)
    loans = {
        # A: rolls to 90+ at age 10, REO, liquidated with a loss
        "A": (v07, ["0"] * 8 + ["1", "2", "3", "4", "5", "RA", "RA"],
              ("09", dict(zb_removal_upb="193000", actual_loss="75000", net_sale_proceeds="-120000", total_expenses="2000"))),
        # B: peaks at 60 DPD, cures, prepays -> never a default
        "B": (v07, ["0"] * 5 + ["1", "2", "1"] + ["0"] * 23, ("01", dict(zb_removal_upb="185000"))),
        # C: short sale at age 20 with no 90+ row before it -> default via zero-balance code
        "C": (v07, ["0"] * 21, ("03", dict(zb_removal_upb="150000", actual_loss="20000", net_sale_proceeds="C"))),
        # D: 90+ at age 5, then cures and stays active -> still a default (absorbing)
        "D": (v07, ["0", "0", "1", "2", "2", "3", "2", "1"] + ["0"] * 40, None),
        "E": (v15, ["0"] * 46, None),
        "F": (v15, ["0"] * 46, None),
    }
    for year, fp in ((2007, v07), (2015, v15)):
        ids = [k for k, v in loans.items() if v[0] == fp]
        (raw / f"sample_orig_{year}.txt").write_text(
            "\n".join(_orig(i, fp, "9999" if i == "F" else "720") for i in ids) + "\n")
        (raw / f"sample_perf_{year}.txt").write_text(
            "\n".join(r for i in ids for r in _svcg(i, fp, loans[i][1], loans[i][2])) + "\n")
    return run(raw, out)


def outcome(con, loan_id):
    cols = "defaulted, default_age, default_period, upb_at_default, loss_resolved, actual_loss, net_sale_proceeds"
    return con.execute(f"SELECT {cols} FROM loan_outcome WHERE loan_id = ?", [loan_id]).fetchone()


def test_90dpd_then_reo(con):
    assert outcome(con, "A") == (True, 10, date(2008, 1, 1), 195000.0, True, 75000.0, -120000.0)


def test_60dpd_cure_is_not_default(con):
    assert outcome(con, "B")[:2] == (False, None)


def test_credit_event_without_90dpd_uses_removal_upb(con):
    d = outcome(con, "C")
    assert d[:5] == (True, 20, date(2008, 11, 1), 150000.0, True)
    assert d[6] is None  # 'C' = covered, not a number


def test_default_is_absorbing(con):
    assert outcome(con, "D")[:5] == (True, 5, date(2007, 8, 1), 197500.0, False)


def test_missing_codes_become_null(con):
    assert con.execute("SELECT credit_score FROM orig WHERE loan_id = 'F'").fetchone()[0] is None


def test_vintage_curve(con):
    cdr = dict(con.execute("SELECT age, cum_default_rate FROM vintage_curve WHERE vintage = 2007").fetchall())
    assert (cdr[4], cdr[5], cdr[10], cdr[19], cdr[20], cdr[47]) == (0, 0.25, 0.5, 0.5, 0.75, 0.75)
    assert max(r[0] for r in con.execute("SELECT cum_default_rate FROM vintage_curve WHERE vintage = 2015").fetchall()) == 0
    # 2015 loans are observed for 46 months only: the curve must stop there, not extend flat
    assert con.execute("SELECT MAX(age) FROM vintage_curve WHERE vintage = 2015").fetchone()[0] == 45


def test_quality_report_clean(con):
    q = quality_report(con)
    assert (q["loans"], q["defaults"], q["default_rate"]) == (6, 3, 0.5)
    # loan A: 193000 UPB + 2000 expenses - 120000 proceeds = 75000 loss; loan C has no numeric proceeds
    assert (q["loss_identity_checked"], q["loss_identity_within_1_dollar"]) == (1, 1)
    for k in ("duplicate_loan_ids", "duplicate_loan_months", "perf_loans_without_origination",
              "orig_loans_without_performance", "unparsed_delq_status_rows", "defaults_missing_ead"):
        assert q[k] == 0, k


def test_wrong_column_count_is_rejected(tmp_path):
    (tmp_path / "sample_orig_2007.txt").write_text("720|200703|N\n")
    (tmp_path / "sample_perf_2007.txt").write_text("x|200703\n")
    with pytest.raises(ValueError, match="layout has changed"):
        run(tmp_path, tmp_path / "out")


def test_pd_panel_cohorts(con):
    from ecl.pd_model import build_panel
    build_panel(con)
    got = {(l, c): (d, m) for l, c, d, m in con.execute(
        "SELECT loan_id, cohort, default_12m, months_delq FROM pd_panel").fetchall()}
    # Dec 2007: A is 60 days late and defaults Jan 2008; C defaults Nov 2008; B never; D already defaulted (excluded)
    assert got[("A", 2007)] == (True, 2)
    assert got[("C", 2007)] == (True, 0)
    assert got[("B", 2007)] == (False, 0) and got[("B", 2008)] == (False, 0)
    # D defaulted Aug 2007, then paid on time from Nov 2007: 12 clean months end Oct 2008, so it is back from Dec 2008
    assert ("D", 2007) not in got and sorted(c for l, c in got if l == "D") == [2008, 2009, 2010]
    assert con.execute("SELECT bool_and(prior_default) FROM pd_panel WHERE loan_id = 'D'").fetchone()[0]
    assert not con.execute("SELECT bool_or(prior_default) FROM pd_panel WHERE loan_id <> 'D'").fetchone()[0]
    assert con.execute("SELECT outcome, cure_period FROM default_episode WHERE loan_id = 'D'").fetchone() == ("cured", date(2008, 10, 1))
    assert ("A", 2008) not in got and ("C", 2008) not in got and ("B", 2009) not in got   # gone after default / prepayment
    assert sorted(c for l, c in got if l == "E") == [2015, 2016, 2017, 2018]
    ltv = con.execute("SELECT cur_ltv, orig_ltv FROM pd_panel WHERE loan_id = 'B' AND cohort = 2008").fetchone()
    assert ltv[0] > ltv[1]   # California prices fell 2007-08, so marked-to-market LTV must exceed 80


def test_lgd_sample(con):
    from pathlib import Path
    from ecl.pd_model import build_panel
    build_panel(con)
    con.execute((Path(__file__).resolve().parents[1] / "sql/05_lgd_sample.sql").read_text())
    got = {r[0]: r[1:] for r in con.execute("SELECT loan_id, outcome, severity_raw FROM lgd_sample").fetchall()}
    assert set(got) == {"A", "C", "D"}                      # only defaulted loans
    assert got["A"][0] == "liquidated" and abs(got["A"][1] - 75000 / 195000) < 1e-9
    assert got["C"][0] == "liquidated" and abs(got["C"][1] - 20000 / 150000) < 1e-9
    assert got["D"] == ("cured", None)
    # A defaulted Jan 2008 from the Dec 2007 snapshot: 195000 at default vs 195500 at snapshot
    f = con.execute("SELECT ead_factor, defaults FROM ead_check WHERE cohort = 2007").fetchone()
    assert f[1] == 2 and abs(f[0] - (195000 + 150000) / (195500 + 195500)) < 1e-9


def test_ecl_engine_arithmetic():
    """One loan, hand-set models: PD 2%, LGD 0.5 x 0.4 = 20%, prepayment 10%, zero interest, 24 months left."""
    import numpy as np
    import pandas as pd
    from ecl.ecl_engine import INCENTIVE_BINS, NODELQ, make_path, project
    from ecl.lgd_model import FEATURES
    loan = pd.DataFrame([dict(upb=100000.0, value_now=200000.0, loan_age=336, orig_term=360, current_rate=0.0,
                              credit_score=700, dti=30, months_delq=0, modified=False, prior_default=False, occupancy="P", loan_purpose="P",
                              num_borrowers=2, state="CA", property_type="SF", has_mi=False)])
    const = float(np.log(0.02 / 0.98))
    zero = lambda cols, c: {"const": c, **{k: 0.0 for k in cols}}
    models = {"pd": {"with_status": zero(NODELQ + ["delq_30", "delq_60"], const), "no_status": zero(NODELQ, const), "ead_factor": 1.0},
              "lgd": {"features": FEATURES, "severity_cap": 1.5, "liquidation": zero(FEATURES, 0.0), "severity": zero(FEATURES, 0.4)},
              "prepay": np.full(len(INCENTIVE_BINS) - 1, 0.10)}
    path = make_path(pd.DataFrame(columns=["d_unemp", "hpi_growth", "mortgage_rate"]).astype(float).reindex([2026]).fillna(0.0), 2026, 2, 0.0)
    loan = loan.assign(unemp_level=5.0)
    res = project(loan, path, models)
    assert res["loss"].shape == (1, 2)
    assert np.allclose(res["loss"][0], [0.02 * 0.2 * 100000, 0.98 * 0.9 * 0.02 * 0.2 * 50000])   # 400 and 176.4
    assert np.isclose(res["alive_end"][0], (0.98 * 0.9) ** 2)
