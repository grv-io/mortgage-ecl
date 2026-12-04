"""Column layouts of the Freddie Mac Single-Family Loan-Level Dataset.

Files are pipe-delimited with no header row. Names below follow the
"File Layout & Data Dictionary" section of the dataset User Guide.
Verified against the sample files downloaded on 4 Dec 2026: origination has
31 columns (servicer name is not in it), performance has 35 (the 32 documented
fields, one undocumented code, servicer name, and an empty field from the
trailing pipe). Columns the project uses were checked by profiling values;
orig_col_31 and perf_col_33 are unidentified and unused.
ingest.py refuses to load a file whose column count differs, so a layout
change in a future release fails loudly instead of shifting columns.
"""

ORIG_COLS = [
    "credit_score", "first_payment_date", "first_time_buyer", "maturity_date",
    "msa", "mi_pct", "num_units", "occupancy", "cltv", "dti", "orig_upb",
    "ltv", "orig_rate", "channel", "ppm_flag", "amortization_type", "state",
    "property_type", "postal_code", "loan_id", "loan_purpose", "orig_term",
    "num_borrowers", "seller", "super_conforming",
    "pre_relief_loan_id", "program_indicator", "relief_refi",
    "valuation_method", "interest_only", "orig_col_31",
]

SVCG_COLS = [
    "loan_id", "period", "upb", "delq_status", "loan_age",
    "months_to_maturity", "defect_settlement_date", "modification_flag",
    "zb_code", "zb_date", "current_rate", "deferred_upb", "ddlpi",
    "mi_recoveries", "net_sale_proceeds", "non_mi_recoveries",
    "total_expenses", "legal_costs", "maintenance_costs",
    "taxes_insurance", "misc_expenses", "actual_loss",
    "cum_modification_cost", "step_mod_flag", "payment_deferral", "eltv",
    "zb_removal_upb", "delinquent_accrued_interest", "disaster_delq",
    "borrower_assistance", "month_modification_cost", "interest_bearing_upb",
    "perf_col_33", "servicer", "trailing_empty",
]

# Zero-balance codes that are credit events (loan left the pool with a loss
# process): 02 third-party sale, 03 short sale / charge-off, 09 REO disposition.
# 01 = prepaid or matured, 96 = repurchase, 15/16 = note / reperforming sale.
CREDIT_EVENT_ZB = ("02", "03", "09")
