-- Conformed layer: a monthly employee snapshot built from event-level HRIS history.
-- Every attribute is taken "as of" the month end, so no column can see the future.

CREATE OR REPLACE TABLE dim_month AS
SELECT CAST(m AS DATE) AS month_start, CAST(last_day(m) AS DATE) AS month_end
FROM generate_series(
    (SELECT CAST(date_trunc('month', min(pay_period)) AS TIMESTAMP) FROM stg_payroll),
    (SELECT CAST(date_trunc('month', max(pay_period)) AS TIMESTAMP) FROM stg_payroll),
    INTERVAL 1 MONTH) AS t(m);

-- a fixed order of employees that does not depend on the secret key: pseudonyms sort differently under another key, and
-- samples and model fits depend on row order. It uses only columns already in the warehouse, so it identifies no one new
CREATE OR REPLACE TABLE int_person_order AS
WITH h AS (
    SELECT pid, count(*) AS events, sum(base_pay_annual) AS pay, min(org_unit) AS first_unit, max(org_unit) AS last_unit
    FROM stg_job_history GROUP BY pid
)
SELECT w.pid, row_number() OVER (ORDER BY w.hire_date, w.termination_date, w.legal_entity, w.hire_source, w.termination_type,
                                          h.events, h.pay, h.first_unit, h.last_unit, w.pid) AS person_no
FROM stg_workers w LEFT JOIN h USING (pid);

-- one row per worker per month in which they were employed at any point
CREATE OR REPLACE TABLE int_spine AS
SELECT w.pid, d.month_start, d.month_end, w.hire_date, w.termination_date, w.termination_type,
       w.regretted, w.legal_entity, w.location_country AS country, w.hire_source
FROM stg_workers w
JOIN dim_month d
  ON w.hire_date <= d.month_end
 AND (w.termination_date IS NULL OR w.termination_date >= d.month_start);

-- job state per worker and day: when several events share a date, the last one (highest event_id) wins,
-- so the as-of join below never has to choose between tied rows
CREATE OR REPLACE TABLE int_job_state AS
SELECT * FROM stg_job_history
QUALIFY row_number() OVER (PARTITION BY pid, effective_date ORDER BY event_id DESC) = 1;

CREATE OR REPLACE TABLE int_promotions AS
SELECT pid, effective_date FROM stg_job_history WHERE event IN ('Promotion', 'Hire');
CREATE OR REPLACE TABLE int_manager_changes AS
SELECT pid, effective_date FROM stg_job_history WHERE event = 'Manager Change';

CREATE OR REPLACE TABLE fct_employee_month AS
WITH job AS (
    SELECT s.*, j.org_unit, j.business_unit, j.job_family,
           CAST(substr(j.job_level, 2) AS INTEGER) AS job_level, j.job_level AS job_level_code,
           j.base_pay_annual, j.currency
    FROM int_spine s
    ASOF LEFT JOIN int_job_state j ON s.pid = j.pid AND s.month_end >= j.effective_date
), promo AS (
    SELECT job.*, p.effective_date AS last_promo_date
    FROM job ASOF LEFT JOIN int_promotions p ON job.pid = p.pid AND job.month_end >= p.effective_date
), mgr AS (
    SELECT promo.*, m.effective_date AS last_manager_change
    FROM promo ASOF LEFT JOIN int_manager_changes m ON promo.pid = m.pid AND promo.month_end >= m.effective_date
), eng AS (
    SELECT mgr.*, v.engagement_score, v.survey_date
    FROM mgr ASOF LEFT JOIN stg_surveys v ON mgr.pid = v.pid AND mgr.month_end >= v.survey_date
), rat AS (
    SELECT eng.*, r.rating
    FROM eng ASOF LEFT JOIN stg_reviews r ON eng.pid = r.pid AND eng.month_end >= r.review_date
), lms AS (
    SELECT s.pid, s.month_end, count(*) FILTER (WHERE l.completed) AS training_12m
    FROM int_spine s JOIN stg_lms l
      ON l.pid = s.pid AND l.assigned_date <= s.month_end AND l.assigned_date > s.month_end - INTERVAL 12 MONTH
    GROUP BY 1, 2
)
SELECT
    r.month_start AS month,
    r.pid,
    o.person_no,
    r.org_unit,
    r.business_unit,
    r.job_family,
    r.job_level,
    r.country,
    r.legal_entity,
    r.hire_source,
    round(r.base_pay_annual * fx.eur_rate, 0)                                   AS pay_eur,
    round(r.base_pay_annual / pr.range_mid, 4)                                  AS compa_ratio,
    date_diff('month', r.hire_date, r.month_end)                                AS tenure_months,
    date_diff('month', coalesce(r.last_promo_date, r.hire_date), r.month_end)   AS months_since_promo,
    coalesce(date_diff('month', r.last_manager_change, r.month_end) <= 6, FALSE) AS manager_changed_6m,
    r.engagement_score,
    date_diff('month', r.survey_date, r.month_end)                              AS engagement_age_months,
    r.rating,
    coalesce(lms.training_12m, 0)                                               AS training_12m,
    r.hire_date BETWEEN r.month_start AND r.month_end                           AS hired_in_month,
    coalesce(r.termination_date BETWEEN r.month_start AND r.month_end, FALSE)   AS exited_in_month,
    CASE WHEN r.termination_date BETWEEN r.month_start AND r.month_end THEN r.termination_type END AS exit_type,
    CASE WHEN r.termination_date BETWEEN r.month_start AND r.month_end THEN r.regretted = 'Y' END   AS regretted_exit,
    (r.termination_date IS NULL OR r.termination_date > r.month_end)            AS active_end
FROM rat r
JOIN int_person_order o ON o.pid = r.pid
LEFT JOIN stg_fx fx ON fx.currency = r.currency
LEFT JOIN stg_pay_ranges pr
  ON pr.job_family = r.job_family AND pr.job_level = r.job_level_code AND pr.country = r.country
LEFT JOIN lms ON lms.pid = r.pid AND lms.month_end = r.month_end;
