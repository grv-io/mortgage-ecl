-- 12-month PD panel, cohort approach.
-- One row per loan per December snapshot in which the loan is alive, less than 90 days late and not in
-- a default episode (never defaulted, or defaulted and since cured: see 02b_cure_episodes.sql).
-- Target: does a new default episode start in the following 12 months?
-- Every loan-level column is known at the snapshot date, and so is unemp_level (state unemployment rate at
-- the snapshot). Two macro columns (d_unemp_12m, hpi_growth_12m) describe the outcome window on purpose: the
-- model is a PD *conditional on a macro path*, which is what a stress test needs.
-- Unemployment is the state's own rate (fourth-quarter average); the national rate is used where a state has none.
-- Requires tables state_hpi(state, year, q, hpi), us_macro(year, q, unemployment, hpi), state_unemp(state, year, unemployment).

CREATE OR REPLACE TABLE pd_panel AS
WITH snap AS (
    SELECT loan_id, period AS snap_date, year(period) AS cohort, upb, months_delq, loan_age, modified,
           prior_default, next_episode_start
    FROM perf_state
    WHERE month(period) = 12 AND NOT in_episode
      AND zb_code IS NULL AND NOT is_reo AND COALESCE(months_delq, 0) < 3 AND upb > 0
)
SELECT
    s.loan_id, s.cohort, s.snap_date, o.vintage, o.state,
    s.upb, s.months_delq, s.loan_age, s.modified, s.prior_default, s.next_episode_start,
    o.credit_score, o.ltv AS orig_ltv, o.dti, o.occupancy, o.loan_purpose, o.num_borrowers, o.orig_rate,
    -- mark-to-market LTV: balance today / (value at origination grown by the state house price index)
    100.0 * s.upb / NULLIF((o.orig_upb / (o.ltv / 100.0))
        * COALESCE(h1.hpi / h0.hpi, u1.hpi / u0.hpi), 0)                                  AS cur_ltv,
    h1.hpi IS NULL OR h0.hpi IS NULL                                                       AS used_national_hpi,
    100.0 * (COALESCE(h2.hpi / h1.hpi, u2.hpi / u1.hpi) - 1)                               AS hpi_growth_12m,
    COALESCE(s2.unemployment - s1.unemployment, u2.unemployment - u1.unemployment)         AS d_unemp_12m,
    COALESCE(s1.unemployment, u1.unemployment)                                             AS unemp_level,
    u2.unemployment - u1.unemployment                                                      AS d_unemp_national,
    s1.unemployment IS NULL OR s2.unemployment IS NULL                                     AS used_national_unemp,
    COALESCE(s.next_episode_start <= s.snap_date + INTERVAL 12 MONTH, FALSE)               AS default_12m
FROM snap s
JOIN orig o USING (loan_id)
LEFT JOIN state_hpi h0 ON h0.state = o.state AND h0.year = year(o.first_payment_date) AND h0.q = quarter(o.first_payment_date)
LEFT JOIN state_hpi h1 ON h1.state = o.state AND h1.year = s.cohort     AND h1.q = 4
LEFT JOIN state_hpi h2 ON h2.state = o.state AND h2.year = s.cohort + 1 AND h2.q = 4
LEFT JOIN state_unemp s1 ON s1.state = o.state AND s1.year = s.cohort
LEFT JOIN state_unemp s2 ON s2.state = o.state AND s2.year = s.cohort + 1
LEFT JOIN us_macro  u0 ON u0.year = year(o.first_payment_date) AND u0.q = quarter(o.first_payment_date)
LEFT JOIN us_macro  u1 ON u1.year = s.cohort     AND u1.q = 4
JOIN      us_macro  u2 ON u2.year = s.cohort + 1 AND u2.q = 4;     -- drops cohorts whose 12-month window is not complete
