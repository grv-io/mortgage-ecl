-- Cumulative default rate by origination year and loan age:
--   CDR(vintage, age) = loans defaulted at or before `age` / loans originated in `vintage`
-- Curves stop at the oldest age the whole vintage has been observed for, so a
-- young vintage is not shown as "flat" where it simply has no data yet.

CREATE OR REPLACE TABLE vintage_curve AS
WITH v AS (
    SELECT vintage, COUNT(*) AS n_loans,
           date_diff('month', MAX(o.first_payment_date), (SELECT MAX(period) FROM perf)) AS max_full_age
    FROM orig o JOIN loan_outcome USING (loan_id, vintage)
    GROUP BY vintage
),
ages AS (SELECT UNNEST(range(0, 361)) AS age),
d AS (
    SELECT vintage, default_age, COUNT(*) AS n_def
    FROM loan_outcome WHERE defaulted GROUP BY vintage, default_age
)
SELECT
    v.vintage, a.age, v.n_loans,
    COALESCE(SUM(d.n_def), 0)                         AS cum_defaults,
    COALESCE(SUM(d.n_def), 0) * 1.0 / v.n_loans       AS cum_default_rate
FROM v
JOIN ages a ON a.age <= v.max_full_age
LEFT JOIN d ON d.vintage = v.vintage AND d.default_age <= a.age
GROUP BY v.vintage, a.age, v.n_loans
ORDER BY v.vintage, a.age;
