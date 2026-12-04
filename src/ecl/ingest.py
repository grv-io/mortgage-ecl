"""Stage 1: raw Freddie Mac text files -> cleaned tables -> default flags -> vintage curves.

Usage:  python -m ecl.ingest [raw_dir] [out_dir]
Defaults: data/raw/freddie  ->  data/processed
"""
import sys
from pathlib import Path

import duckdb

from .schema import ORIG_COLS, SVCG_COLS

ROOT = Path(__file__).resolve().parents[2]
SQL_DIR = ROOT / "sql"


def _check_layout(files, expected, kind):
    """Fail before loading if a file's column count is not what schema.py expects."""
    for f in files:
        with open(f, encoding="latin-1") as fh:
            n = fh.readline().rstrip("\n").count("|") + 1
        if n != expected:
            raise ValueError(
                f"{f.name}: {n} columns, expected {expected} for a {kind} file. "
                "The dataset layout has changed; update src/ecl/schema.py from the User Guide."
            )


def _load_raw(con, files, cols, table):
    columns = "{" + ", ".join(f"'{c}': 'VARCHAR'" for c in cols) + "}"
    paths = "[" + ", ".join("'" + f.as_posix() + "'" for f in files) + "]"
    con.execute(
        f"CREATE OR REPLACE TABLE {table} AS SELECT * FROM read_csv({paths}, delim='|', "
        f"header=false, columns={columns}, filename=true, quote='', escape='')"
    )


def run(raw_dir=ROOT / "data/raw/freddie", out_dir=ROOT / "data/processed"):
    raw_dir, out_dir = Path(raw_dir), Path(out_dir)
    orig_files = sorted(raw_dir.rglob("*orig_*.txt"))
    svcg_files = sorted([*raw_dir.rglob("*perf_*.txt"), *raw_dir.rglob("*svcg_*.txt")])
    if not orig_files or not svcg_files:
        raise FileNotFoundError(
            f"No Freddie Mac files under {raw_dir}. Expected sample_orig_YYYY.txt and "
            "sample_perf_YYYY.txt (unzipped). See README, 'Getting the data'."
        )
    _check_layout(orig_files, len(ORIG_COLS), "origination")
    _check_layout(svcg_files, len(SVCG_COLS), "performance")

    out_dir.mkdir(parents=True, exist_ok=True)
    con = duckdb.connect(str(out_dir / "ecl.duckdb"))
    _load_raw(con, orig_files, ORIG_COLS, "raw_orig")
    _load_raw(con, svcg_files, SVCG_COLS, "raw_svcg")
    for script in ("01_clean.sql", "02_default.sql", "02b_cure_episodes.sql", "03_vintage_curves.sql"):
        con.execute((SQL_DIR / script).read_text())
    con.execute("DROP TABLE raw_orig; DROP TABLE raw_svcg;")
    return con


def quality_report(con):
    """Checks a validator would ask for before trusting anything built on this data."""
    q = lambda s: con.execute(s).fetchone()[0]
    rep = {
        "loans": q("SELECT COUNT(*) FROM orig"),
        "loan_months": q("SELECT COUNT(*) FROM perf"),
        "vintages": q("SELECT COUNT(DISTINCT vintage) FROM orig"),
        "duplicate_loan_ids": q("SELECT COUNT(*) - COUNT(DISTINCT loan_id) FROM orig"),
        "duplicate_loan_months": q("SELECT COUNT(*) FROM (SELECT 1 FROM perf GROUP BY loan_id, period HAVING COUNT(*) > 1)"),
        "perf_loans_without_origination": q("SELECT COUNT(DISTINCT loan_id) FROM perf ANTI JOIN orig USING (loan_id)"),
        "orig_loans_without_performance": q("SELECT COUNT(*) FROM orig ANTI JOIN perf USING (loan_id)"),
        "unparsed_delq_status_rows": q("SELECT COUNT(*) FROM perf WHERE months_delq IS NULL AND NOT is_reo"),
        "defaults": q("SELECT COUNT(*) FROM loan_outcome WHERE defaulted"),
        "default_rate": q("SELECT AVG(defaulted::INT) FROM loan_outcome"),
        "defaults_missing_ead": q("SELECT COUNT(*) FROM loan_outcome WHERE defaulted AND upb_at_default IS NULL"),
        "loss_resolved_loans": q("SELECT COUNT(*) FROM loan_outcome WHERE loss_resolved"),
        "loss_resolved_missing_actual_loss": q("SELECT COUNT(*) FROM loan_outcome WHERE loss_resolved AND actual_loss IS NULL"),
        # Sign convention seen in the files: loss and expenses positive, proceeds and recoveries negative, so
        #   actual_loss = removal UPB + delinquent interest + expenses + net sale proceeds + MI rec. + non-MI rec.
        "loss_identity_checked": q("SELECT COUNT(*) FROM loan_outcome WHERE loss_resolved AND actual_loss IS NOT NULL AND net_sale_proceeds IS NOT NULL"),
        "loss_identity_within_1_dollar": q("""SELECT COUNT(*) FROM loan_outcome WHERE loss_resolved AND actual_loss IS NOT NULL AND net_sale_proceeds IS NOT NULL
            AND ABS(actual_loss - (zb_removal_upb + COALESCE(delinquent_accrued_interest, 0) + COALESCE(total_expenses, 0)
                + net_sale_proceeds + COALESCE(mi_recoveries, 0) + COALESCE(non_mi_recoveries, 0))) <= 1"""),
    }
    for col in ("credit_score", "ltv", "dti", "orig_upb"):
        rep[f"null_share_{col}"] = q(f"SELECT AVG(({col} IS NULL)::INT) FROM orig")
    return rep


if __name__ == "__main__":
    con = run(*sys.argv[1:3])
    for k, v in quality_report(con).items():
        print(f"{k:38s} {v:,.4f}" if isinstance(v, float) else f"{k:38s} {v:,}")
    print("\nZero-balance codes (final):")
    print(con.execute("SELECT final_zb_code, COUNT(*) n FROM loan_outcome GROUP BY 1 ORDER BY 2 DESC").df().to_string(index=False))
    print("\nDefault rate by vintage:")
    print(con.execute("SELECT vintage, COUNT(*) loans, SUM(defaulted::INT) defaults, ROUND(AVG(defaulted::INT), 4) rate FROM loan_outcome GROUP BY 1 ORDER BY 1").df().to_string(index=False))
