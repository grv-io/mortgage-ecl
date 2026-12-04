# Mortgage ECL and stress-testing engine

Expected credit loss (PD x LGD x EAD) on Freddie Mac single-family mortgages,
projected under the Federal Reserve's 2026 supervisory scenarios.

## Status

| Stage | What | State |
|---|---|---|
| 1 | Ingest, cleaning, default definition, vintage curves, macro inputs | built, run on real data |
| 2 | PD model (12-month, macro-linked) | built, run on real data |
| 3 | LGD (two-part) and EAD | built, run on real data |
| 4 | Lifetime ECL under Baseline / Severely Adverse, with back-tests | built, run on real data |
| 5 | Validation memo, challenger model, sensitivity tests; two findings fixed and everything rerun | built, run on real data |
| 6 | Dashboard (Streamlit, four tabs) | built |

## Getting the data

Loan data is licensed and is not in this repo (`data/raw/freddie/` is git-ignored).

1. Register (free) at https://www.freddiemac.com/research/datasets/sf-loanlevel-dataset
2. Download the **sample** files (50,000 loans per origination year), e.g. `sample_2005.zip` ... `sample_2019.zip`.
3. Unzip into `data/raw/freddie/` so it holds `sample_orig_YYYY.txt` and `sample_perf_YYYY.txt`.

Macro inputs are already in `data/raw/macro/` (public): Fed 2026 final supervisory
scenarios and the FHFA all-transactions state house price index.

## Run

```
.venv\Scripts\activate
set PYTHONPATH=src
python -m ecl.macro      # macro tables
python -m ecl.ingest     # loan tables, default flags, vintage curves, data-quality report
python -m ecl.fetch_state_unemployment   # once: state unemployment from the BLS public API (file is already in data/raw/macro)
python -m ecl.pd_model   # PD model
python -m ecl.lgd_model  # LGD model and EAD check
python -m ecl.ecl_engine # lifetime expected loss under both scenarios, back-tests
python -m ecl.validation # challenger, crisis hold-out, stability, sensitivity
pytest                   # default-logic tests
streamlit run dashboard/app.py   # dashboard; reads outputs/ only
```

## Default definition

First month a loan is 90+ days past due, in REO, or removed with zero-balance
code 02 / 03 / 09 (`sql/02_default.sql`). A defaulted loan returns to the healthy book after 12 months in a row paid on time; a later default is a new episode (`sql/02b_cure_episodes.sql`).

## Dashboard

![Dashboard](docs/dashboard.png)

Documents: `docs/Project_Deep_Dive.pdf`, `docs/Validation_Memo.pdf`.

## Headline result

December 2025 book of 106,337 loans, $13.33 bn. Lifetime expected loss: 0.05% of balance in the Fed's 2026 Baseline, 0.32% in Severely Adverse (5.9×). Validation supports a range of about 0.04% to 0.20% and 0.27% to 0.57%. The first build gave 0.15% and 0.57%; `docs/Validation_Memo.pdf` explains what changed and why.
