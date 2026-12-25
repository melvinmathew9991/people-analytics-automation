-- Staging: one table per pseudonymised source file. No business logic here.
CREATE OR REPLACE TABLE stg_workers      AS SELECT * FROM read_parquet('{clean}/hris_workers.parquet');
CREATE OR REPLACE TABLE stg_job_history  AS SELECT * FROM read_parquet('{clean}/hris_job_history.parquet');
CREATE OR REPLACE TABLE stg_pay_ranges   AS SELECT * FROM read_parquet('{clean}/hris_pay_ranges.parquet');
CREATE OR REPLACE TABLE stg_reviews      AS SELECT * FROM read_parquet('{clean}/perf_reviews.parquet');
CREATE OR REPLACE TABLE stg_surveys      AS SELECT * FROM read_parquet('{clean}/survey_responses.parquet');
CREATE OR REPLACE TABLE stg_lms          AS SELECT * FROM read_parquet('{clean}/lms_completions.parquet');
CREATE OR REPLACE TABLE stg_requisitions AS SELECT * FROM read_parquet('{clean}/ats_requisitions.parquet');
CREATE OR REPLACE TABLE stg_applications AS SELECT * FROM read_parquet('{clean}/ats_applications.parquet');
CREATE OR REPLACE TABLE stg_payroll      AS SELECT * FROM read_parquet('{clean}/payroll_headcount.parquet');
CREATE OR REPLACE TABLE stg_fx           AS SELECT * FROM read_parquet('{clean}/fx_rates.parquet');
