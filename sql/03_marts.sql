-- Marts: star schema for dashboards and reports. No identifiers, no protected attributes.

CREATE OR REPLACE TABLE dim_date AS
SELECT month_start AS month, month_end, year(month_start) AS year, month(month_start) AS month_of_year,
       strftime(month_start, '%Y-%m') AS month_label
FROM dim_month;

CREATE OR REPLACE TABLE dim_org AS
SELECT DISTINCT org_unit, business_unit, split_part(org_unit, ' - ', 2) AS country
FROM stg_job_history;

CREATE OR REPLACE TABLE dim_job AS
SELECT DISTINCT job_family, CAST(substr(job_level, 2) AS INTEGER) AS job_level,
       job_family || '|' || CAST(substr(job_level, 2) AS INTEGER) AS job_category
FROM stg_job_history;

CREATE OR REPLACE TABLE dim_location AS
SELECT DISTINCT location_country AS country, legal_entity FROM stg_workers;

CREATE OR REPLACE TABLE mart_unit_month AS
SELECT month, org_unit, business_unit, country,
       count(*) FILTER (WHERE NOT hired_in_month)                                AS headcount_start,
       count(*) FILTER (WHERE active_end)                                        AS headcount_end,
       count(*) FILTER (WHERE hired_in_month)                                    AS hires,
       count(*) FILTER (WHERE exited_in_month AND exit_type = 'Voluntary')       AS voluntary_exits,
       count(*) FILTER (WHERE exited_in_month AND exit_type = 'Involuntary')     AS involuntary_exits,
       count(*) FILTER (WHERE exited_in_month AND regretted_exit)                AS regretted_exits,
       avg(engagement_score)                                                     AS avg_engagement,
       avg(compa_ratio)                                                          AS avg_compa_ratio
FROM fct_employee_month
GROUP BY ALL;

CREATE OR REPLACE TABLE fct_requisition AS
SELECT r.req_id, r.opened_date, r.filled_date, r.status, r.org_unit, r.job_family,
       CAST(substr(r.job_level, 2) AS INTEGER) AS job_level, r.hiring_cost_eur, r.internal_fill,
       date_diff('day', r.opened_date, r.filled_date) AS days_to_fill,
       count(a.application_id)                                  AS applications,
       count(*) FILTER (WHERE a.final_stage = 'Hired')          AS hires,
       count(*) FILTER (WHERE a.final_stage = 'Offer Declined') AS offers_declined,
       any_value(a.source) FILTER (WHERE a.final_stage = 'Hired') AS hire_source
FROM stg_requisitions r
LEFT JOIN stg_applications a ON a.req_id = r.req_id
GROUP BY ALL;

CREATE OR REPLACE TABLE fct_application AS
SELECT a.application_id, a.req_id, a.source, a.applied_date, a.final_stage,
       r.org_unit, r.job_family, r.internal_fill,
       a.final_stage IN ('Screen', 'Interview', 'Offer Declined', 'Hired') AS reached_screen,
       a.final_stage IN ('Interview', 'Offer Declined', 'Hired')           AS reached_interview,
       a.final_stage IN ('Offer Declined', 'Hired')                        AS reached_offer,
       a.final_stage = 'Hired'                                             AS hired
FROM stg_applications a JOIN stg_requisitions r ON r.req_id = a.req_id;

-- Hiring-source quality: process-level outcomes of external hires, never a score for any applicant.
CREATE OR REPLACE TABLE mart_source_quality AS
WITH hires AS (
    SELECT a.source, w.pid, w.hire_date, w.termination_date, w.termination_type
    FROM stg_applications a
    JOIN stg_requisitions r ON r.req_id = a.req_id AND NOT r.internal_fill
    JOIN stg_workers w ON w.pid = a.hired_pid
    WHERE a.final_stage = 'Hired'
), first_review AS (
    SELECT h.pid, arg_min(v.rating, v.review_date) AS first_rating
    FROM hires h JOIN stg_reviews v ON v.pid = h.pid AND v.review_date > h.hire_date
    GROUP BY 1
), horizon AS (SELECT max(month_end) AS end_date FROM dim_month)
SELECT h.source,
       count(*) AS hires,
       count(*) FILTER (WHERE h.hire_date + INTERVAL 90 DAY <= horizon.end_date)  AS hires_observed_90d,
       avg(CASE WHEN h.termination_date IS NULL OR h.termination_date > h.hire_date + INTERVAL 90 DAY THEN 1 ELSE 0 END)
           FILTER (WHERE h.hire_date + INTERVAL 90 DAY <= horizon.end_date)       AS retention_90d,
       count(*) FILTER (WHERE h.hire_date + INTERVAL 365 DAY <= horizon.end_date) AS hires_observed_1y,
       avg(CASE WHEN h.termination_date IS NULL OR h.termination_date > h.hire_date + INTERVAL 365 DAY THEN 1 ELSE 0 END)
           FILTER (WHERE h.hire_date + INTERVAL 365 DAY <= horizon.end_date)      AS retention_1y,
       avg(fr.first_rating) AS avg_first_rating,
       count(fr.first_rating) AS rated_hires
FROM hires h CROSS JOIN horizon LEFT JOIN first_review fr ON fr.pid = h.pid
GROUP BY h.source, horizon.end_date;
