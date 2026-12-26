"""Exports the star schema Power BI reads: aggregated facts plus conformed dimensions, as CSV.

Nothing here is at person level. There is no requisition table: a filled requisition is one hire, and its
agency fee is a share of that person's salary. Hiring figures come from the KPI and funnel tables instead.
Team exits and hires are totals over separate 12-month periods, because monthly team counts are nearly all
under MIN_CELL and overlapping periods could be subtracted from each other. Team averages are rounded so one
leaver cannot be read from the change between months. Protected attributes appear only inside the aggregated
pay-equity table.
"""

from __future__ import annotations

from pathlib import Path

import duckdb
import pandas as pd

from pa.config import OUTPUTS, POWERBI, WAREHOUSE
from pa.suppress import suppress, suppress_counts

TABLES = {
    "dim_date": "SELECT month, month_end, year, month_of_year, month_label FROM dim_date ORDER BY month",
    "dim_org": "SELECT org_unit, business_unit, country FROM dim_org ORDER BY org_unit",
    "dim_job": "SELECT job_family, job_level, job_category FROM dim_job ORDER BY job_family, job_level",
    "dim_location": "SELECT country, legal_entity FROM dim_location ORDER BY country",
}

UNIT_MONTH = """
    SELECT month, org_unit, count(*) AS headcount_end, count(engagement_score) AS respondents,
           round(avg(engagement_score::DECIMAL(4, 1)), 1) AS avg_engagement, round(avg(compa_ratio), 2) AS avg_compa_ratio
    FROM fct_employee_month WHERE active_end GROUP BY ALL ORDER BY month, org_unit"""

# whole 12-month periods counted from the first month, so a new month never shifts a published period: two overlapping
# periods could be subtracted to show one month. `month` is the last month of the period
UNIT_YEAR = """
    WITH m AS (SELECT month, (row_number() OVER (ORDER BY month) - 1) // 12 AS period FROM dim_date),
         p AS (SELECT period, max(month) AS last_month FROM m GROUP BY period HAVING count(*) = 12)
    SELECT p.last_month AS month, u.org_unit, u.business_unit, round(sum(u.headcount_end) / 12.0, 1) AS avg_headcount,
           sum(u.hires) AS hires, sum(u.voluntary_exits) AS voluntary_exits, sum(u.regretted_exits) AS regretted_exits
    FROM mart_unit_month u JOIN m USING (month) JOIN p USING (period) GROUP BY ALL ORDER BY month, org_unit"""

# Model outputs that are already aggregated and suppressed upstream.
MODEL_OUTPUTS = {
    "fct_team_risk": "attrition_team_risk.parquet",
    "fct_pay_equity": "pay_equity.parquet",
    "fct_headcount_forecast": "headcount_forecast.parquet",
    "fct_kpi": "kpi_unit_month.parquet",
    "fct_funnel": "funnel_by_source.parquet",
    "fct_source_quality": "source_quality.parquet",
}


def unit_month(con: duckdb.DuckDBPyConnection) -> pd.DataFrame:
    df = suppress(con.execute(UNIT_MONTH).df(), "respondents", ["avg_engagement"]).drop(columns=["suppressed", "respondents"])
    df = df.assign(n=df["headcount_end"])
    return suppress(df, "n", ["headcount_end", "avg_engagement", "avg_compa_ratio"]).drop(columns=["n", "suppressed"])


def unit_year(con: duckdb.DuckDBPyConnection) -> pd.DataFrame:
    counts = ["hires", "voluntary_exits", "regretted_exits"]
    df = suppress_counts(con.execute(UNIT_YEAR).df(), counts, ["month", "business_unit"])
    df = df.assign(n=df["avg_headcount"])
    return suppress(df, "n", ["avg_headcount", *counts]).drop(columns=["n", "suppressed", "business_unit"])


def export(db: Path = WAREHOUSE, outputs: Path = OUTPUTS, out: Path = POWERBI) -> dict[str, int]:
    out.mkdir(parents=True, exist_ok=True)
    counts: dict[str, int] = {}
    con = duckdb.connect(str(db), read_only=True)
    try:
        frames = {name: con.execute(sql).df() for name, sql in TABLES.items()}
        frames |= {"fct_unit_month": unit_month(con), "fct_unit_year": unit_year(con)}
        for name, df in frames.items():
            df.to_csv(out / f"{name}.csv", index=False)
            counts[name] = len(df)
    finally:
        con.close()
    for name, file in MODEL_OUTPUTS.items():
        path = outputs / file
        if not path.exists():
            continue  # model step skipped; Power BI shows the page empty rather than failing the export
        df = pd.read_parquet(path)
        if "pid" in df.columns:
            raise AssertionError(f"{file} holds person-level rows and cannot be exported")
        df.to_csv(out / f"{name}.csv", index=False)
        counts[name] = len(df)
    return counts
