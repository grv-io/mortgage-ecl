-- FIRST default per loan (used for the vintage curves). Later cures and repeat defaults are in 02b_cure_episodes.sql.
--   the FIRST month in which the loan is 90+ days past due (months_delq >= 3),
--   is in REO, or leaves the pool through a credit-event zero-balance code
--   (02 third-party sale, 03 short sale / charge-off, 09 REO disposition).
-- 90+ DPD is the Basel "unlikely to pay / past due" backstop.

CREATE OR REPLACE TABLE perf_flagged AS
SELECT
    *,
    (COALESCE(months_delq, 0) >= 3 OR is_reo OR COALESCE(zb_code, '') IN ('02', '03', '09')) AS in_default,
    LAG(upb) OVER (PARTITION BY loan_id ORDER BY period)                                    AS prev_upb
FROM perf;

CREATE OR REPLACE TABLE loan_outcome AS
WITH first_default AS (
    SELECT
        loan_id,
        MIN(period)                                       AS default_period,
        MIN(loan_age)                                     AS default_age,
        -- balance owed when default was first observed (EAD); a zero-balance
        -- row reports UPB = 0, so fall back to the removal / prior-month UPB
        arg_min(COALESCE(NULLIF(upb, 0), zb_removal_upb, prev_upb), period) AS upb_at_default
    FROM perf_flagged
    WHERE in_default
    GROUP BY loan_id
),
last_row AS (
    SELECT
        loan_id,
        MAX(period)                  AS last_period,
        MAX(loan_age)                AS last_age,
        arg_max(zb_code, period)     AS final_zb_code,
        arg_max(actual_loss, period) AS actual_loss,
        arg_max(net_sale_proceeds, period)     AS net_sale_proceeds,
        arg_max(net_sale_proceeds_raw, period) AS net_sale_proceeds_raw,
        arg_max(mi_recoveries, period)         AS mi_recoveries,
        arg_max(non_mi_recoveries, period)     AS non_mi_recoveries,
        arg_max(total_expenses, period)        AS total_expenses,
        arg_max(zb_removal_upb, period)        AS zb_removal_upb,
        arg_max(delinquent_accrued_interest, period) AS delinquent_accrued_interest
    FROM perf
    GROUP BY loan_id
)
SELECT
    o.loan_id,
    o.vintage,
    d.default_period IS NOT NULL                     AS defaulted,
    d.default_period,
    d.default_age,
    d.upb_at_default,
    l.last_period,
    l.last_age,
    l.final_zb_code,
    COALESCE(l.final_zb_code IN ('02', '03', '09'), FALSE) AS loss_resolved,   -- workout finished, loss fields are final
    l.actual_loss, l.net_sale_proceeds, l.net_sale_proceeds_raw,
    l.mi_recoveries, l.non_mi_recoveries, l.total_expenses, l.zb_removal_upb,
    l.delinquent_accrued_interest
FROM orig o
JOIN last_row l USING (loan_id)
LEFT JOIN first_default d USING (loan_id);
