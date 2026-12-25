-- OPM marts: department x month and segment x month. Counts only; no record-level data exists here.

CREATE OR REPLACE TABLE dim_opm_month AS
SELECT DISTINCT month FROM stg_opm_stock ORDER BY month;

CREATE OR REPLACE TABLE mart_opm_dept_month AS
WITH s AS (
    SELECT month, department, sum(headcount) AS headcount FROM stg_opm_stock GROUP BY ALL
), f AS (
    SELECT month, department,
           sum(n) FILTER (WHERE flow = 'accession')                                     AS accessions,
           sum(n) FILTER (WHERE flow = 'accession' AND flow_type = 'new_hire')          AS new_hires,
           sum(n) FILTER (WHERE flow = 'accession' AND flow_type = 'transfer_in')       AS transfers_in,
           sum(n) FILTER (WHERE flow = 'separation')                                    AS separations,
           sum(n) FILTER (WHERE flow = 'separation' AND flow_type = 'quit')             AS quits,
           sum(n) FILTER (WHERE flow = 'separation' AND flow_type = 'retirement')       AS retirements,
           sum(n) FILTER (WHERE flow = 'separation' AND flow_type = 'rif_or_termination') AS rif_or_termination,
           sum(n) FILTER (WHERE flow = 'separation' AND flow_type = 'transfer_out')     AS transfers_out,
           sum(n) FILTER (WHERE flow = 'separation' AND flow_type = 'other')            AS other_separations,
           sum(n) FILTER (WHERE flow = 'separation' AND drp)                            AS drp_separations
    FROM stg_opm_flows GROUP BY ALL
), keys AS (
    SELECT d.month, k.department FROM dim_opm_month d CROSS JOIN (SELECT DISTINCT department FROM stg_opm_stock) k
)
SELECT k.month, k.department,
       coalesce(s.headcount, 0)          AS headcount,
       coalesce(f.accessions, 0)         AS accessions,
       coalesce(f.new_hires, 0)          AS new_hires,
       coalesce(f.transfers_in, 0)       AS transfers_in,
       coalesce(f.separations, 0)        AS separations,
       coalesce(f.quits, 0)              AS quits,
       coalesce(f.retirements, 0)        AS retirements,
       coalesce(f.rif_or_termination, 0) AS rif_or_termination,
       coalesce(f.transfers_out, 0)      AS transfers_out,
       coalesce(f.other_separations, 0)  AS other_separations,
       coalesce(f.drp_separations, 0)    AS drp_separations
FROM keys k LEFT JOIN s USING (month, department) LEFT JOIN f USING (month, department)
ORDER BY k.department, k.month;

-- One row per month, dimension and segment value (occupational category, age bracket,
-- length-of-service band, supervisory status). Age and service band are as recorded on the
-- snapshot for the stock and on the personnel action for separations.
CREATE OR REPLACE TABLE mart_opm_segment_month AS
WITH s AS (
    SELECT month,
           CASE WHEN grouping(occupational_category) = 0 THEN 'occupational_category'
                WHEN grouping(age_bracket) = 0 THEN 'age_bracket'
                WHEN grouping(los_band) = 0 THEN 'length_of_service'
                ELSE 'supervisory' END AS dimension,
           coalesce(occupational_category, age_bracket, los_band, supervisory) AS segment,
           sum(headcount) AS headcount
    FROM stg_opm_stock
    GROUP BY GROUPING SETS ((month, occupational_category), (month, age_bracket), (month, los_band), (month, supervisory))
), f AS (
    SELECT month,
           CASE WHEN grouping(occupational_category) = 0 THEN 'occupational_category'
                WHEN grouping(age_bracket) = 0 THEN 'age_bracket'
                WHEN grouping(los_band) = 0 THEN 'length_of_service'
                ELSE 'supervisory' END AS dimension,
           coalesce(occupational_category, age_bracket, los_band, supervisory) AS segment,
           sum(n) FILTER (WHERE flow_type = 'quit') AS quits,
           sum(n) FILTER (WHERE flow_type NOT IN ('transfer_out')) AS separations
    FROM stg_opm_flows WHERE flow = 'separation'
    GROUP BY GROUPING SETS ((month, occupational_category), (month, age_bracket), (month, los_band), (month, supervisory))
)
SELECT s.month, s.dimension, s.segment, s.headcount, coalesce(f.quits, 0) AS quits, coalesce(f.separations, 0) AS separations
FROM s LEFT JOIN f USING (month, dimension, segment)
ORDER BY dimension, segment, month;
