"""Stage 6: interactive dashboard.   Run:  streamlit run dashboard/app.py

Reads only the aggregated result tables in outputs/. No loan-level data is needed or shown,
so this page can be shared without the Freddie Mac files.
"""
from pathlib import Path

import altair as alt
import pandas as pd
import streamlit as st

OUT = Path(__file__).resolve().parents[1] / "outputs"
st.set_page_config(page_title="Mortgage ECL stress test", layout="wide")

try:
    DARK = st.context.theme.type == "dark"
except Exception:
    DARK = False
# Categorical slots validated for colour-blind separation in both modes (dataviz validator).
C = dict(blue="#338ced", orange="#e76624", aqua="#00a888", violet="#9887ef", neutral="#9c9c9c",
         grid="#303030", axis="#474747", text="#efefef", muted="#9c9c9c", surface="#191919") if DARK else \
    dict(blue="#257de0", orange="#f47230", aqua="#00b894", violet="#6a4ce2", neutral="#666666",
         grid="#e7e7e7", axis="#c2c2c2", text="#191919", muted="#666666", surface="#ffffff")
SCEN = {"baseline": "Baseline", "severely_adverse": "Severely Adverse"}
SCEN_SCALE = alt.Scale(domain=list(SCEN.values()), range=[C["blue"], C["orange"]])


def style(chart, height=300):
    return (chart.properties(height=height, background="transparent")
            .configure_view(stroke=None)
            .configure_axis(gridColor=C["grid"], domainColor=C["axis"], tickColor=C["axis"], labelColor=C["muted"],
                            titleColor=C["muted"], gridDash=[], labelFontSize=12, titleFontSize=12, titleFontWeight="normal")
            .configure_legend(labelColor=C["text"], titleColor=C["muted"], orient="top", title=None, labelFontSize=12,
                              symbolType="circle"))


def show(chart, table, height=300, fmt=None):
    st.altair_chart(style(chart, height), width="stretch")
    with st.expander("Show as table"):
        st.dataframe(table.style.format(fmt or {}, precision=2) if fmt is not None else table, hide_index=True, width="stretch")


@st.cache_data
def load(name, **kw):
    return pd.read_csv(OUT / name, **kw)


summary = load("ecl_summary.csv").set_index("scenario")
by_year = load("ecl_by_year.csv")
seg = load("ecl_by_segment.csv")
paths = load("ecl_scenario_paths.csv").rename(columns={"Unnamed: 0": "year"})
backtest = load("ecl_backtest.csv")
vintage = load("vintage_curve_annual.csv")
calib = load("pd_calibration_by_cohort.csv")
sens = load("val_sensitivity.csv")
stress = load("val_challenger_under_stress.csv")
holdout = load("val_crisis_holdout.csv")

# ------------------------------------------------------------------ header
st.title("Mortgage expected credit loss and stress test")
st.caption("750,000 Freddie Mac mortgages · PD × LGD × EAD · Federal Reserve 2026 supervisory scenarios · "
           "book as of December 2025")

scen_label = st.radio("Scenario for the detail views", list(SCEN.values()), horizontal=True, index=1)
scen = {v: k for k, v in SCEN.items()}[scen_label]
scen_color = C["blue"] if scen == "baseline" else C["orange"]
b, a = summary.loc["baseline"], summary.loc["severely_adverse"]

k = st.columns(5)
k[0].metric("Book", f"${b.balance_usd_m / 1000:.2f} bn", f"{int(b.loans):,} loans", delta_color="off", delta_arrow="off")
k[1].metric("Lifetime loss, Baseline", f"${b.lifetime_ecl_usd_m:.1f} m", f"{b.lifetime_ecl_pct:.3f}% of balance", delta_color="off", delta_arrow="off")
k[2].metric("Lifetime loss, Severely Adverse", f"${a.lifetime_ecl_usd_m:.1f} m", f"{a.lifetime_ecl_pct:.2f}% of balance", delta_color="off", delta_arrow="off")
k[3].metric("Stress multiple", f"{a.lifetime_ecl_usd_m / b.lifetime_ecl_usd_m:.1f}×", "lifetime loss, stress ÷ baseline", delta_color="off", delta_arrow="off")
k[4].metric("Defaults within 3 years", f"{a.default_rate_3y_pct:.1f}%", f"{b.default_rate_3y_pct:.1f}% in Baseline", delta_color="off", delta_arrow="off")
st.caption("Validation supports a range, not a point: Baseline about 0.04% to 0.20% of balance, Severely Adverse about 0.27% to 0.57%. "
           "See the Validation tab.")

tab1, tab2, tab3, tab4 = st.tabs(["Stress test", "Where the risk sits", "Does the model work?", "Validation"])

# ------------------------------------------------------------------ tab 1
with tab1:
    c1, c2 = st.columns([3, 2])
    with c1:
        st.subheader("Expected loss by year")
        d = by_year[by_year.year <= 2031].assign(Scenario=lambda x: x.scenario.map(SCEN))
        chart = alt.Chart(d).mark_bar(size=20, cornerRadiusEnd=4).encode(
            x=alt.X("year:O", title=None, axis=alt.Axis(labelAngle=0)),
            xOffset=alt.XOffset("Scenario:N", sort=list(SCEN.values())),
            y=alt.Y("loss_usd_m:Q", title="Expected loss, $ million"),
            color=alt.Color("Scenario:N", scale=SCEN_SCALE),
            tooltip=[alt.Tooltip("year:O", title="Year"), "Scenario", alt.Tooltip("loss_usd_m:Q", title="Loss, $m", format=".1f"),
                     alt.Tooltip("avg_pd_pct:Q", title="Average PD, %", format=".2f"),
                     alt.Tooltip("avg_lgd_pct:Q", title="Average LGD, %", format=".1f"),
                     alt.Tooltip("share_alive_at_start_pct:Q", title="Loans still alive, %", format=".0f")])
        t = d.pivot(index="year", columns="Scenario", values="loss_usd_m").reset_index().rename(columns={"year": "Year"})
        show(chart, t, 320, {c: "{:.1f}" for c in SCEN.values()})
        share = by_year[by_year.scenario == "severely_adverse"].set_index("year").loss_usd_m
        st.caption(f"{100 * share.iloc[0] / a.lifetime_ecl_usd_m:.0f}% of the stressed lifetime loss lands in {share.index[0]}, "
                   "because the Fed scenario puts the shock at the start.")
    with c2:
        st.subheader("What the scenarios assume")
        p = paths[paths.year <= 2030].assign(Scenario=lambda x: x.scenario.map(SCEN))
        for col, title in (("d_unemp", "Change in unemployment rate over the year, points"),
                           ("hpi_growth", "House price growth over the year, %")):
            base = alt.Chart(p).encode(
                x=alt.X("year:O", title=None, axis=alt.Axis(labelAngle=0)),
                y=alt.Y(f"{col}:Q", title=None, axis=alt.Axis(tickCount=5)),
                color=alt.Color("Scenario:N", scale=SCEN_SCALE, legend=alt.Legend() if col == "d_unemp" else None),
                tooltip=[alt.Tooltip("year:O", title="Year"), "Scenario", alt.Tooltip(f"{col}:Q", title=title, format=".1f")])
            ch = base.mark_line(strokeWidth=2) + base.mark_point(size=80, filled=True, opacity=1, stroke=C["surface"], strokeWidth=2)
            st.markdown(f"**{title}**")
            st.altair_chart(style(ch, 190), width="stretch")
        with st.expander("Show as table"):
            st.dataframe(p[["year", "Scenario", "d_unemp", "hpi_growth", "mortgage_rate"]].round(2), hide_index=True, width="stretch")
        st.caption("2026 to 2028 are the Federal Reserve's published paths. From 2029 the model reverts to long-run averages.")

# ------------------------------------------------------------------ tab 2
with tab2:
    names = {"history": "Default history", "status": "Payment status today", "ltv_band": "Current loan-to-value", "vintage_group": "Year the loan was made"}
    by = st.radio("Split the book by", list(names.values()), horizontal=True)
    key = {v: k for k, v in names.items()}[by]
    d = seg[seg.by == key].copy()
    d["Group"] = d.segment.astype(str) + "  (" + d.loans.map("{:,}".format) + " loans)"
    long = d.melt(id_vars=["Group", "loans", "balance_usd_m"], value_vars=["ecl_baseline_pct", "ecl_severely_adverse_pct"],
                  var_name="s", value_name="pct")
    long["Scenario"] = long.s.map({"ecl_baseline_pct": "Baseline", "ecl_severely_adverse_pct": "Severely Adverse"})
    order = d.sort_values("ecl_severely_adverse_pct", ascending=False).Group.tolist()
    st.subheader("Lifetime expected loss as a share of balance")
    chart = alt.Chart(long).mark_bar(size=14, cornerRadiusEnd=4).encode(
        y=alt.Y("Group:N", sort=order, title=None, axis=alt.Axis(labelLimit=320), scale=alt.Scale(paddingInner=0.45, paddingOuter=0.25)),
        yOffset=alt.YOffset("Scenario:N", sort=list(SCEN.values()), scale=alt.Scale(paddingInner=0.15)),
        x=alt.X("pct:Q", title="% of balance", axis=alt.Axis(tickCount=6)), color=alt.Color("Scenario:N", scale=SCEN_SCALE),
        tooltip=["Group", "Scenario", alt.Tooltip("pct:Q", title="Loss, % of balance", format=".2f"),
                 alt.Tooltip("balance_usd_m:Q", title="Balance, $m", format=",.0f")])
    t = d[["segment", "loans", "balance_usd_m", "ecl_baseline_pct", "ecl_severely_adverse_pct"]].rename(
        columns={"segment": "Group", "loans": "Loans", "balance_usd_m": "Balance, $m", "ecl_baseline_pct": "Baseline, %",
                 "ecl_severely_adverse_pct": "Severely Adverse, %"})
    show(chart, t, 130 + 56 * len(d), {"Balance, $m": "{:,.0f}", "Baseline, %": "{:.2f}", "Severely Adverse, %": "{:.2f}", "Loans": "{:,}"})
    st.caption("Risk is concentrated in a small number of loans: those already late, with little equity, or with an earlier default. "
               "Groups with very few loans can show a high rate on a small balance.")

    st.subheader("How loans from each year have performed")
    yrs = sorted(vintage.vintage.unique())
    pick = st.selectbox("Highlight loans made in", yrs, index=yrs.index(2007))
    v = vintage.assign(years=vintage.age / 12, rate=100 * vintage.cum_default_rate)
    v = v[v.years <= 15]
    others = alt.Chart(v[v.vintage != pick]).mark_line(strokeWidth=1.2, opacity=0.55, color=C["neutral"]).encode(
        x=alt.X("years:Q", title="Years since the loan was made", axis=alt.Axis(tickMinStep=1)), y=alt.Y("rate:Q", title="Loans that have defaulted, %"),
        detail="vintage:N", tooltip=[alt.Tooltip("vintage:N", title="Made in"), alt.Tooltip("years:Q", title="Years"),
                                    alt.Tooltip("rate:Q", title="Defaulted, %", format=".1f")])
    hv = v[v.vintage == pick]
    hl = alt.Chart(hv).encode(x="years:Q", y="rate:Q", tooltip=[alt.Tooltip("vintage:N", title="Made in"),
                                                                alt.Tooltip("years:Q", title="Years"),
                                                                alt.Tooltip("rate:Q", title="Defaulted, %", format=".1f")])
    end = alt.Chart(hv.tail(1)).mark_text(align="left", dx=8, fontSize=13, fontWeight="bold", color=C["text"]).encode(
        x="years:Q", y="rate:Q", text=alt.Text("rate:Q", format=".1f"))
    chart = others + hl.mark_line(strokeWidth=2.5, color=C["blue"]) + \
        hl.mark_point(size=70, filled=True, opacity=1, color=C["blue"], stroke=C["surface"], strokeWidth=2) + end
    t = v.pivot(index="years", columns="vintage", values="rate").reset_index().rename(columns={"years": "Years"})
    t.columns = [str(c) for c in t.columns]
    st.markdown(f"**Cumulative first-default rate. Blue: loans made in {pick}. Grey: every other year, 2005 to 2019.**")
    show(chart, t, 340, {c: "{:.1f}" for c in t.columns})
    st.caption("Loans made in 2006 and 2007 defaulted far more than any other year. The late rise in recent years is the COVID payment holiday.")

# ------------------------------------------------------------------ tab 3
with tab3:
    c1, c2 = st.columns(2)
    AM = alt.Scale(domain=["Actual", "Model"], range=[C["neutral"], C["aqua"]])
    with c1:
        st.subheader("Back-test: loss over three years")
        d = backtest.melt(id_vars="start", value_vars=["loss_3y_actual_pct", "loss_3y_model_pct"], var_name="s", value_name="pct")
        d["Series"] = d.s.map({"loss_3y_actual_pct": "Actual", "loss_3y_model_pct": "Model"})
        chart = alt.Chart(d).mark_bar(size=22, cornerRadiusEnd=4).encode(
            x=alt.X("start:N", title="Engine started from", sort=None, axis=alt.Axis(labelAngle=0)),
            xOffset=alt.XOffset("Series:N", sort=["Actual", "Model"]),
            y=alt.Y("pct:Q", title="Loss, % of starting balance"), color=alt.Color("Series:N", scale=AM),
            tooltip=[alt.Tooltip("start:N", title="Start"), "Series", alt.Tooltip("pct:Q", title="3-year loss, %", format=".2f")])
        t = backtest[["start", "loans", "default_3y_actual_pct", "default_3y_model_pct", "loss_3y_actual_pct", "loss_3y_model_pct"]].rename(
            columns={"start": "Start", "loans": "Loans", "default_3y_actual_pct": "Defaulted, actual %", "default_3y_model_pct": "Defaulted, model %",
                     "loss_3y_actual_pct": "Loss, actual %", "loss_3y_model_pct": "Loss, model %"})
        show(chart, t, 320, {c: "{:.2f}" for c in t.columns if "%" in c} | {"Loans": "{:,}"})
        st.caption("The engine is run from a past December with the economy that actually followed, using the models trained on "
                   "2005 to 2015. Close going into the crisis; about half the actual loss from 2010; somewhat high in calm years.")
    with c2:
        st.subheader("Default rate by year: actual against model")
        d = calib.assign(outcome_year=calib.cohort + 1, Actual=100 * calib.actual, Model=100 * calib.predicted)
        long = d.melt(id_vars=["outcome_year", "sample"], value_vars=["Actual", "Model"], var_name="Series", value_name="pct")
        base = alt.Chart(long).encode(
            x=alt.X("outcome_year:O", title="Year", axis=alt.Axis(labelAngle=0, labelOverlap=True)),
            y=alt.Y("pct:Q", title="Loans defaulting within the year, %"), color=alt.Color("Series:N", scale=AM),
            tooltip=[alt.Tooltip("outcome_year:O", title="Year"), "Series", alt.Tooltip("pct:Q", title="Default rate, %", format=".2f"),
                     alt.Tooltip("sample:N", title="Sample")])
        chart = base.mark_line(strokeWidth=2) + base.mark_point(size=70, filled=True, opacity=1, stroke=C["surface"], strokeWidth=2)
        t = d[["outcome_year", "sample", "Actual", "Model"]].rename(columns={"outcome_year": "Year", "sample": "Sample"})
        show(chart, t, 320, {"Actual": "{:.2f}", "Model": "{:.2f}"})
        st.caption("Model trained on 2006 to 2016. 2020 and 2021 are the COVID payment holidays, which it was not trained on "
                   "and cannot see. Every other year from 2017 is unseen data, where it runs about 20% low; the final model "
                   "used for today's book is re-estimated with those years included.")

# ------------------------------------------------------------------ tab 4
with tab4:
    c1, c2 = st.columns([3, 2])
    with c1:
        st.subheader(f"What moves the answer: {scen_label}")
        col = f"{scen}_pct"
        d = sens.assign(label=sens.change.str.replace(" (stress only)", "", regex=False))
        d = d[~((scen == "baseline") & d.change.str.contains("stress only"))]
        built = float(d.loc[d.change == "as built", col].iloc[0])
        bars = alt.Chart(d).mark_bar(size=18, cornerRadiusEnd=4, color=scen_color).encode(
            y=alt.Y("label:N", sort=alt.EncodingSortField(col, order="descending"), title=None, axis=alt.Axis(labelLimit=420)),
            x=alt.X(f"{col}:Q", title="Lifetime expected loss, % of balance"),
            tooltip=[alt.Tooltip("label:N", title="Change"), alt.Tooltip(f"{col}:Q", title="Loss, % of balance", format=".2f"),
                     alt.Tooltip(f"{scen}_change_pct:Q", title="Change from as built, %", format="+.0f")])
        text = bars.mark_text(align="left", dx=6, color=C["text"], fontSize=12).encode(text=alt.Text(f"{col}:Q", format=".2f"))
        rule = alt.Chart(pd.DataFrame({"x": [built]})).mark_rule(color=C["axis"], strokeWidth=1).encode(x="x:Q")
        t = d[["label", col, f"{scen}_change_pct"]].rename(columns={"label": "Change", col: "Loss, % of balance", f"{scen}_change_pct": "Change from as built, %"})
        show(rule + bars + text, t, 60 + 34 * len(d), {"Loss, % of balance": "{:.2f}", "Change from as built, %": "{:+.0f}"})
        st.caption("One assumption is changed at a time. The line marks the result as built. Baseline loss is most sensitive to "
                   "how low loss-given-default can go; stressed loss is most sensitive to the house price path.")
    with c2:
        st.subheader("Why not a more powerful model?")
        MS = alt.Scale(domain=["Logistic (the model)", "XGBoost"], range=[C["aqua"], C["violet"]])
        d = stress.melt(id_vars="economy", value_vars=["logistic_pd", "xgboost_pd"], var_name="s", value_name="pd")
        d["Model"] = d.s.map({"logistic_pd": "Logistic (the model)", "xgboost_pd": "XGBoost"})
        d["pct"] = 100 * d.pd
        d["Economy"] = d.economy.map({"baseline 2026": "Baseline", "worst year in training (2008 cohort)": "Unemployment +3.0 (most seen in training)",
                                      "severely adverse 2026": "Unemployment +4.5 (Fed stress)"})
        order = ["Baseline", "Unemployment +3.0 (most seen in training)", "Unemployment +4.5 (Fed stress)"]
        chart = alt.Chart(d).mark_bar(size=14, cornerRadiusEnd=4).encode(
            y=alt.Y("Economy:N", sort=order, title=None, axis=alt.Axis(labelLimit=300), scale=alt.Scale(paddingInner=0.45, paddingOuter=0.25)),
            yOffset=alt.YOffset("Model:N", sort=MS.domain, scale=alt.Scale(paddingInner=0.15)),
            x=alt.X("pct:Q", title="First-year PD of today's book, %", axis=alt.Axis(tickCount=6)),
            color=alt.Color("Model:N", scale=MS),
            tooltip=["Economy", "Model", alt.Tooltip("pct:Q", title="PD, %", format=".2f")])
        t = d.pivot(index="Economy", columns="Model", values="pct").loc[order].reset_index()
        show(chart, t, 300, {c: "{:.2f}" for c in MS.domain})
        st.caption("XGBoost ranks loans better in normal times (AUC 0.866 against 0.850), but its answer barely moves between a "
                   "3.0-point and a 4.5-point rise in unemployment. A tree model cannot go beyond what it was trained on.")
        st.subheader("Would it have seen the crisis coming?")
        h = holdout[holdout.cohort != "all"].assign(Year=lambda x: x.cohort.astype(int) + 1)
        t = pd.DataFrame({"Year": h.Year, "Actual, %": 100 * h.actual, "Trained with the crisis, %": 100 * h.model_trained_with_crisis,
                          "Trained without it, %": 100 * h.model_trained_without_crisis})
        st.dataframe(t.style.format({c: "{:.2f}" for c in t.columns if "%" in c}), hide_index=True, width="stretch")
        tot = holdout[holdout.cohort == "all"].iloc[0]
        st.caption(f"With 2008 to 2010 removed from training, the model catches {100 * tot.model_trained_without_crisis / tot.actual:.0f}% "
                   "of the defaults. The first version, which used only national unemployment, caught 59%.")

st.divider()
st.caption("Sources: Freddie Mac Single-Family Loan-Level Dataset (sample files, 2005 to 2019 originations), Federal Reserve 2026 "
           "supervisory scenarios, FHFA state house price index. Self-validated student project; not a reserve estimate.")
