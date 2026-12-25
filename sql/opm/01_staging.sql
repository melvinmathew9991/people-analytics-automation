-- OPM FWD staging: the per-file aggregates written by pa.opm.source, limited to the analysis window.
-- Stock = on-board employees in the monthly snapshot; flows = accessions and separations processed in the month.

CREATE OR REPLACE TABLE stg_opm_stock AS
SELECT * FROM read_parquet('{agg}/stock_*.parquet')
WHERE month BETWEEN DATE '{start}' AND DATE '{end}';

-- Occupational series -> category, from the employment snapshots, where the category is always recorded.
-- purity = share of people in the series that carry its most common category (1.0 when unambiguous).
CREATE OR REPLACE TABLE ref_opm_series_category AS
WITH c AS (
    SELECT occupational_series_code, occupational_category, sum(n) AS n
    FROM read_parquet('{agg}/seriesmap_*.parquet') GROUP BY ALL
)
SELECT occupational_series_code, arg_max(occupational_category, n) AS occupational_category,
       max(n) / sum(n) AS purity, sum(n) AS people
FROM c GROUP BY 1;

-- Flows whose category OPM left as 'NO DATA REPORTED' get it from their series code; occ_imputed marks them.
CREATE OR REPLACE TABLE stg_opm_flows AS
SELECT f.month, f.flow, f.flow_type, f.drp, f.department,
       CASE WHEN f.occ_series IS NOT NULL AND r.occupational_category IS NOT NULL
            THEN r.occupational_category ELSE f.occupational_category END AS occupational_category,
       f.occ_series IS NOT NULL AND r.occupational_category IS NOT NULL AS occ_imputed,
       f.age_bracket, f.los_band, f.supervisory, f.n
FROM read_parquet('{agg}/flows_*.parquet') f
LEFT JOIN ref_opm_series_category r ON r.occupational_series_code = f.occ_series
WHERE f.month BETWEEN DATE '{start}' AND DATE '{end}';
