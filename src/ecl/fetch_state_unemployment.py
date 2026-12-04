"""Download monthly state unemployment rates (BLS Local Area Unemployment Statistics, seasonally adjusted).

Usage:  python -m ecl.fetch_state_unemployment     -> data/raw/macro/bls_state_unemployment.csv
Uses the public BLS API without a key: 25 series and 10 years per request, so 9 requests in all.
"""
import json
import time
import urllib.request
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parents[2]
OUT = ROOT / "data/raw/macro/bls_state_unemployment.csv"
FIPS = {"AL": "01", "AK": "02", "AZ": "04", "AR": "05", "CA": "06", "CO": "08", "CT": "09", "DE": "10", "DC": "11",
        "FL": "12", "GA": "13", "HI": "15", "ID": "16", "IL": "17", "IN": "18", "IA": "19", "KS": "20", "KY": "21",
        "LA": "22", "ME": "23", "MD": "24", "MA": "25", "MI": "26", "MN": "27", "MS": "28", "MO": "29", "MT": "30",
        "NE": "31", "NV": "32", "NH": "33", "NJ": "34", "NM": "35", "NY": "36", "NC": "37", "ND": "38", "OH": "39",
        "OK": "40", "OR": "41", "PA": "42", "RI": "44", "SC": "45", "SD": "46", "TN": "47", "TX": "48", "UT": "49",
        "VT": "50", "VA": "51", "WA": "53", "WV": "54", "WI": "55", "WY": "56", "PR": "72"}
URL = "https://api.bls.gov/publicAPI/v1/timeseries/data/"


def main():
    series = {f"LASST{f}0000000000003": s for s, f in FIPS.items()}
    ids, rows = list(series), []
    for y0, y1 in ((2004, 2013), (2014, 2023), (2024, 2026)):
        for i in range(0, len(ids), 25):
            body = json.dumps({"seriesid": ids[i:i + 25], "startyear": str(y0), "endyear": str(y1)}).encode()
            req = urllib.request.Request(URL, body, {"Content-Type": "application/json", "User-Agent": "Mozilla/5.0 research-script"})
            res = json.load(urllib.request.urlopen(req, timeout=60))
            assert res["status"] == "REQUEST_SUCCEEDED", res.get("message")
            for s in res["Results"]["series"]:
                for d in s["data"]:
                    if d["period"].startswith("M") and d["period"] != "M13" and d["value"] not in ("-", ""):
                        rows.append((series[s["seriesID"]], int(d["year"]), int(d["period"][1:]), float(d["value"])))
            time.sleep(1)
    df = pd.DataFrame(rows, columns=["state", "year", "month", "unemployment"]).sort_values(["state", "year", "month"])
    df.to_csv(OUT, index=False)
    print(f"{len(df):,} rows, {df.state.nunique()} states, {df.year.min()}-{df.year.max()} -> {OUT}")


if __name__ == "__main__":
    main()
