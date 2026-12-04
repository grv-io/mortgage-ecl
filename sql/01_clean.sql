-- Typed, cleaned copies of the raw files.
-- Freddie Mac encodes "not available" as 9999 / 999 / 99; those become NULL.

CREATE OR REPLACE TABLE orig AS
SELECT
    loan_id,
    CAST(regexp_extract(filename, '(\d{4})\.txt$', 1) AS INT)        AS vintage,
    NULLIF(TRY_CAST(credit_score AS INT), 9999)                     AS credit_score,
    strptime(first_payment_date, '%Y%m')::DATE                      AS first_payment_date,
    NULLIF(TRY_CAST(mi_pct AS INT), 999)                            AS mi_pct,
    NULLIF(TRY_CAST(num_units AS INT), 99)                          AS num_units,
    NULLIF(occupancy, '9')                                          AS occupancy,
    NULLIF(TRY_CAST(cltv AS INT), 999)                              AS cltv,
    NULLIF(TRY_CAST(dti AS INT), 999)                               AS dti,
    TRY_CAST(orig_upb AS DOUBLE)                                    AS orig_upb,
    NULLIF(TRY_CAST(ltv AS INT), 999)                               AS ltv,
    TRY_CAST(orig_rate AS DOUBLE)                                   AS orig_rate,
    NULLIF(channel, '9')                                            AS channel,
    amortization_type,
    state,
    NULLIF(property_type, '99')                                     AS property_type,
    NULLIF(loan_purpose, '9')                                       AS loan_purpose,
    TRY_CAST(orig_term AS INT)                                      AS orig_term,
    NULLIF(TRY_CAST(num_borrowers AS INT), 99)                      AS num_borrowers,
    NULLIF(first_time_buyer, '9')                                   AS first_time_buyer
FROM raw_orig;

CREATE OR REPLACE TABLE perf AS
SELECT
    loan_id,
    strptime(period, '%Y%m')::DATE                                  AS period,
    TRY_CAST(upb AS DOUBLE)                                         AS upb,
    TRY_CAST(delq_status AS INT)                                    AS months_delq,     -- NULL for REO / unknown
    trim(delq_status) IN ('RA', 'R')                                AS is_reo,
    TRY_CAST(loan_age AS INT)                                       AS loan_age,
    NULLIF(trim(zb_code), '')                                       AS zb_code,
    TRY_CAST(current_rate AS DOUBLE)                                AS current_rate,
    NULLIF(TRY_CAST(eltv AS INT), 999)                              AS eltv,
    COALESCE(modification_flag IN ('Y', 'P'), FALSE)                AS modified,         -- Y = this month, P = earlier
    TRY_CAST(zb_removal_upb AS DOUBLE)                              AS zb_removal_upb,
    TRY_CAST(mi_recoveries AS DOUBLE)                               AS mi_recoveries,
    TRY_CAST(net_sale_proceeds AS DOUBLE)                           AS net_sale_proceeds, -- 'C' (covered) / 'U' (unknown) -> NULL
    NULLIF(trim(net_sale_proceeds), '')                             AS net_sale_proceeds_raw,
    TRY_CAST(non_mi_recoveries AS DOUBLE)                           AS non_mi_recoveries,
    TRY_CAST(total_expenses AS DOUBLE)                              AS total_expenses,
    TRY_CAST(actual_loss AS DOUBLE)                                 AS actual_loss,
    TRY_CAST(delinquent_accrued_interest AS DOUBLE)                 AS delinquent_accrued_interest
FROM raw_svcg;
