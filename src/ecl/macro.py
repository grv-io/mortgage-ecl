"""Macro inputs: Fed 2026 supervisory scenarios (national), FHFA state house prices, BLS state unemployment.

Usage:  python -m ecl.macro      -> writes data/processed/macro_*.parquet
"""
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parents[2]
RAW = ROOT / "data/raw/macro"

KEEP = {
    "Unemployment rate": "unemployment",
    "House Price Index (Level)": "hpi",
    "Mortgage rate": "mortgage_rate",
    "Real GDP growth": "real_gdp_growth",
}


def fed_scenarios():
    """History plus Baseline and Severely Adverse paths, one row per scenario-quarter."""
    frames = []
    for name in ("Historic", "Supervisory_Baseline", "Supervisory_Severely_Adverse"):
        df = pd.read_csv(RAW / f"fed_2026_{name}_Domestic.csv")
        df = df.rename(columns=KEEP)[["Scenario Name", "Date", *KEEP.values()]]
        frames.append(df.rename(columns={"Scenario Name": "scenario", "Date": "quarter"}))
    out = pd.concat(frames, ignore_index=True)
    out["quarter"] = pd.PeriodIndex(out["quarter"].str.replace(" ", ""), freq="Q")
    out["scenario"] = out["scenario"].replace(
        {"Actual": "history", "Supervisory Baseline": "baseline", "Supervisory Severely Adverse": "severely_adverse"}
    )
    return out


def state_hpi():
    """FHFA all-transactions index by state and quarter (not seasonally adjusted)."""
    df = pd.read_csv(RAW / "fhfa_hpi_at_state.csv", header=None, names=["state", "year", "q", "hpi"])
    df["quarter"] = pd.PeriodIndex.from_fields(year=df["year"], quarter=df["q"], freq="Q")
    return df[["state", "quarter", "hpi"]]


def state_unemployment():
    """BLS state unemployment rate, fourth-quarter average, one row per state-year (see fetch_state_unemployment.py)."""
    df = pd.read_csv(RAW / "bls_state_unemployment.csv")
    return df[df.month >= 10].groupby(["state", "year"], as_index=False).unemployment.mean()


if __name__ == "__main__":
    out = ROOT / "data/processed"
    out.mkdir(parents=True, exist_ok=True)
    f, s = fed_scenarios(), state_hpi()
    f.astype({"quarter": str}).to_parquet(out / "macro_fed_scenarios.parquet", index=False)
    s.astype({"quarter": str}).to_parquet(out / "macro_state_hpi.parquet", index=False)
    print(f.groupby("scenario")["quarter"].agg(["min", "max", "count"]))
    peak = f[f.scenario != "history"].groupby("scenario").agg(peak_unemployment=("unemployment", "max"), trough_hpi=("hpi", "min"))
    print(peak)
    print(f"state HPI: {s.state.nunique()} states, {s.quarter.min()} to {s.quarter.max()}")
