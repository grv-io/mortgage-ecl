-- Cure rule: a defaulted loan returns to the healthy book after 12 consecutive months paying on time.
-- So a loan can have several default EPISODES. loan_outcome (first default ever) is unchanged and still
-- drives the vintage curves; the PD, LGD and ECL stages use the episodes defined here.
--
--   bad row    : 90+ days late, in REO, or removed with a loss code (02, 03, 09, 15)
--   clean row  : exactly on time, not REO, not removed
--   cure point : the 12th clean row in an unbroken run
--   episode starts at a bad row when the loan is not already in an episode, i.e. it is the first bad
--   row ever, or a cure point lies between the previous bad row and this one.

CREATE OR REPLACE TABLE perf_state AS
WITH a AS (
    SELECT *,
        (in_default OR COALESCE(zb_code, '') = '15')                                   AS bad,
        COALESCE(months_delq = 0 AND NOT is_reo AND zb_code IS NULL, FALSE)            AS clean
    FROM perf_flagged
),
b AS (
    SELECT *, SUM(CASE WHEN clean THEN 0 ELSE 1 END) OVER (PARTITION BY loan_id ORDER BY period) AS island FROM a
),
c AS (
    SELECT *, CASE WHEN clean THEN ROW_NUMBER() OVER (PARTITION BY loan_id, island, clean ORDER BY period) END AS clean_run FROM b
),
d AS (
    SELECT *,
        MAX(CASE WHEN bad THEN period END) OVER (PARTITION BY loan_id ORDER BY period
                                                 ROWS BETWEEN UNBOUNDED PRECEDING AND 1 PRECEDING) AS prev_bad,
        MAX(CASE WHEN clean_run = 12 THEN period END) OVER (PARTITION BY loan_id ORDER BY period)  AS last_cure
    FROM c
),
e AS (
    SELECT *, bad AND (prev_bad IS NULL OR COALESCE(last_cure > prev_bad, FALSE)) AS episode_start FROM d
),
f AS (
    SELECT *,
        MAX(CASE WHEN episode_start THEN period END) OVER (PARTITION BY loan_id ORDER BY period) AS last_start,
        MIN(CASE WHEN episode_start THEN period END) OVER (PARTITION BY loan_id ORDER BY period
                                                 ROWS BETWEEN 1 FOLLOWING AND UNBOUNDED FOLLOWING) AS next_episode_start
    FROM e
)
SELECT
    loan_id, period, upb, loan_age, months_delq, is_reo, zb_code, modified, current_rate,
    episode_start,
    COALESCE(clean_run = 12, FALSE)                                           AS cure_point,
    last_start IS NOT NULL AND COALESCE(last_cure < last_start, TRUE)         AS in_episode,
    last_start IS NOT NULL AND COALESCE(last_cure > last_start, FALSE)        AS prior_default,
    next_episode_start,
    COALESCE(NULLIF(upb, 0), zb_removal_upb, prev_upb)                        AS upb_filled
FROM f
WHERE month(period) = 12 OR episode_start OR clean_run = 12;      -- only the rows later stages need

CREATE OR REPLACE TABLE default_episode AS
WITH s AS (
    SELECT loan_id, period AS start_period, loan_age AS start_age, upb_filled AS upb_at_start, next_episode_start,
           ROW_NUMBER() OVER (PARTITION BY loan_id ORDER BY period) AS episode_no
    FROM perf_state WHERE episode_start
),
cured AS (
    SELECT s.loan_id, s.start_period, MIN(c.period) AS cure_period
    FROM s JOIN perf_state c ON c.loan_id = s.loan_id AND c.cure_point AND c.period > s.start_period
         AND (s.next_episode_start IS NULL OR c.period < s.next_episode_start)
    GROUP BY 1, 2
)
SELECT
    s.loan_id, s.episode_no, s.start_period, s.start_age, s.upb_at_start, cu.cure_period,
    CASE WHEN cu.cure_period IS NOT NULL THEN 'cured'
         WHEN lo.final_zb_code IN ('02', '03', '09', '15') THEN 'liquidated'
         WHEN lo.final_zb_code = '96' THEN 'repurchased'
         WHEN lo.final_zb_code = '01' THEN 'paid_off'
         WHEN lo.final_zb_code = '16' THEN 'reperforming_sale'
         ELSE 'still_in_default' END                                           AS outcome,
    CASE WHEN cu.cure_period IS NULL THEN lo.actual_loss END                   AS actual_loss,
    date_diff('month', s.start_period, COALESCE(cu.cure_period, lo.last_period)) AS months_to_resolution
FROM s
JOIN loan_outcome lo USING (loan_id)
LEFT JOIN cured cu ON cu.loan_id = s.loan_id AND cu.start_period = s.start_period;
