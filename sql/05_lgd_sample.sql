-- LGD sample: one row per default EPISODE, described as of the month the episode started.
-- How the episode ended decides the realised loss:
--   cured              12 straight months on time afterwards: loss 0
--   liquidated         house sold / loan sold at a loss (zero-balance 02, 03, 09, 15): loss = reported actual loss
--   paid_off           loan paid off before completing a cure (01): loss 0
--   reperforming_sale  sold as a re-performing loan before completing a cure (16): no loss reported, treated as 0
--   still_in_default   never cured and still on the books at the end of the data: treated as 0 (old episodes only)
--   repurchased        the seller bought the loan back (96): not a real workout, left out of modelling
-- hpi_growth_24m is the state house price change over the two years AFTER default: like the PD macro
-- inputs it describes the workout period on purpose, so a scenario can drive LGD.
-- Requires tables state_hpi and us_macro (created by ecl.pd_model.build_panel).

CREATE OR REPLACE TABLE lgd_sample AS
SELECT
    e.loan_id, e.episode_no, year(e.start_period) AS default_year, e.start_period AS default_period,
    e.start_age AS default_age, e.upb_at_start AS upb_at_default, e.outcome, e.actual_loss,
    e.actual_loss / e.upb_at_start AS severity_raw, e.months_to_resolution,
    o.state, o.credit_score, o.occupancy, o.property_type, o.ltv AS orig_ltv,
    COALESCE(o.mi_pct, 0) > 0 AS has_mi,
    100.0 * e.upb_at_start / NULLIF((o.orig_upb / (o.ltv / 100.0))
        * COALESCE(h1.hpi / h0.hpi, u1.hpi / u0.hpi), 0) AS cur_ltv_at_default,
    100.0 * (COALESCE(h2.hpi / h1.hpi, u2.hpi / u1.hpi) - 1) AS hpi_growth_24m
FROM default_episode e
JOIN orig o USING (loan_id)
LEFT JOIN state_hpi h0 ON h0.state = o.state AND h0.year = year(o.first_payment_date) AND h0.q = quarter(o.first_payment_date)
LEFT JOIN state_hpi h1 ON h1.state = o.state AND h1.year = year(e.start_period)     AND h1.q = quarter(e.start_period)
LEFT JOIN state_hpi h2 ON h2.state = o.state AND h2.year = year(e.start_period) + 2 AND h2.q = quarter(e.start_period)
LEFT JOIN us_macro  u0 ON u0.year = year(o.first_payment_date) AND u0.q = quarter(o.first_payment_date)
LEFT JOIN us_macro  u1 ON u1.year = year(e.start_period)     AND u1.q = quarter(e.start_period)
LEFT JOIN us_macro  u2 ON u2.year = year(e.start_period) + 2 AND u2.q = quarter(e.start_period);

-- EAD check: balance when the episode started vs balance at the December snapshot up to 12 months earlier.
CREATE OR REPLACE TABLE ead_check AS
SELECT p.cohort, COUNT(*) AS defaults,
       SUM(e.upb_at_start) / SUM(p.upb)                AS ead_factor,
       MEDIAN(e.upb_at_start / p.upb)                  AS median_ratio,
       QUANTILE_CONT(e.upb_at_start / p.upb, 0.05)     AS p5,
       MAX(e.upb_at_start / p.upb)                     AS max_ratio
FROM pd_panel p JOIN default_episode e ON e.loan_id = p.loan_id AND e.start_period = p.next_episode_start
WHERE p.default_12m
GROUP BY p.cohort ORDER BY p.cohort;
