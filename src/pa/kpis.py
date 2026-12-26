"""Computes the KPI catalogue (kpis.yaml) from the warehouse, by business unit and for the company."""

from __future__ import annotations

from pathlib import Path

import pandas as pd
import yaml

from pa.config import OUTPUTS, WAREHOUSE
from pa.suppress import round_base, small_rates, suppress, suppress_counts

CATALOGUE = Path(__file__).with_name("kpis.yaml")

# Averages are taken over decimals: adding floats in another order changes the last digit, so two runs would not match.
# Views every KPI query can use. GROUPING SETS gives one row per business unit plus 'All'.
VIEWS = """
CREATE OR REPLACE TEMP VIEW bu_month AS
SELECT month, coalesce(business_unit, 'All') AS business_unit,
       count(*) FILTER (WHERE active_end)                                    AS headcount_end,
       count(*) FILTER (WHERE hired_in_month)                                AS hires,
       count(*) FILTER (WHERE exited_in_month AND exit_type = 'Voluntary')   AS voluntary_exits,
       count(*) FILTER (WHERE exited_in_month AND regretted_exit)            AS regretted_exits,
       avg(engagement_score::DECIMAL(4, 1)) FILTER (WHERE active_end)        AS avg_engagement,
       count(engagement_score) FILTER (WHERE active_end)                     AS engaged_n,
       avg(compa_ratio::DECIMAL(6, 4)) FILTER (WHERE active_end)        AS avg_compa_ratio
FROM fct_employee_month
GROUP BY GROUPING SETS ((month, business_unit), (month));

CREATE OR REPLACE TEMP VIEW req_month AS
WITH r AS (SELECT r.*, o.business_unit FROM fct_requisition r JOIN dim_org o USING (org_unit) WHERE r.status = 'Filled'),
     agg AS (
        SELECT date_trunc('month', filled_date) AS month, coalesce(business_unit, 'All') AS business_unit,
               count(*) AS filled, count(*) FILTER (WHERE internal_fill) AS internal,
               sum(hiring_cost_eur) FILTER (WHERE NOT internal_fill) AS external_cost,
               median(days_to_fill) AS median_days_to_fill
        FROM r GROUP BY GROUPING SETS ((date_trunc('month', filled_date), business_unit), (date_trunc('month', filled_date))))
SELECT s.month, s.business_unit, coalesce(a.filled, 0) AS filled, coalesce(a.internal, 0) AS internal,
       coalesce(a.external_cost, 0) AS external_cost, a.median_days_to_fill
FROM (SELECT DISTINCT d.month, b.business_unit FROM dim_date d,
      (SELECT DISTINCT business_unit FROM dim_org UNION SELECT 'All') b) s
LEFT JOIN agg a USING (month, business_unit);

CREATE OR REPLACE TEMP VIEW app_month AS
WITH a AS (SELECT a.*, o.business_unit FROM fct_application a JOIN dim_org o USING (org_unit) WHERE reached_offer),
     agg AS (
        SELECT date_trunc('month', applied_date) AS month, coalesce(business_unit, 'All') AS business_unit,
               count(*) AS offers, count(*) FILTER (WHERE hired) AS accepted
        FROM a GROUP BY GROUPING SETS ((date_trunc('month', applied_date), business_unit), (date_trunc('month', applied_date))))
SELECT s.month, s.business_unit, coalesce(a.offers, 0) AS offers, coalesce(a.accepted, 0) AS accepted
FROM (SELECT DISTINCT d.month, b.business_unit FROM dim_date d,
      (SELECT DISTINCT business_unit FROM dim_org UNION SELECT 'All') b) s
LEFT JOIN agg a USING (month, business_unit);
"""


class KPIError(RuntimeError):
    """A KPI definition is malformed or its query failed; the message names the KPI."""


def catalogue(path: Path = CATALOGUE) -> dict[str, dict[str, str]]:
    cat: dict[str, dict[str, str]] = yaml.safe_load(path.read_text())
    required = {"label", "definition", "unit", "better", "owner", "grain", "sql"}
    for name, spec in cat.items():
        missing = required - set(spec)
        if missing:
            raise KPIError(f"{name}: missing fields {sorted(missing)}")
    return cat


def compute(db: Path = WAREHOUSE, path: Path = CATALOGUE) -> pd.DataFrame:
    """Long table: kpi, month, business_unit, value, base (to the nearest 10), suppressed."""
    import duckdb  # here, so the API image, which only reads finished results, does not need it

    cat = catalogue(path)
    con = duckdb.connect(str(db), read_only=True)
    frames = []
    try:
        con.execute(VIEWS)
        for name, spec in cat.items():
            try:
                df = con.execute(spec["sql"]).df()
            except duckdb.Error as exc:
                raise KPIError(f"{name}: {exc}") from exc
            if list(df.columns) != ["month", "business_unit", "value", "base"]:
                raise KPIError(f"{name}: query must return month, business_unit, value, base; got {list(df.columns)}")
            frames.append(df.assign(kpi=name))
    finally:
        con.close()
    out = pd.concat(frames, ignore_index=True)
    out["month"] = pd.to_datetime(out["month"])
    out = suppress(out, "base", ["value"])
    # KPIs that count people are themselves small cells; the company row is a total, not one of its units
    count_kpis = [name for name, spec in cat.items() if spec["unit"] == "people"]
    units = out["kpi"].isin(count_kpis) & (out["business_unit"] != "All")
    for part in (units, out["kpi"].isin(count_kpis) & (out["business_unit"] == "All")):
        hidden = suppress_counts(out[part], ["value"], ["kpi", "month"])["value"]
        out.loc[part, "suppressed"] |= hidden.isna()
        out.loc[part, "value"] = hidden
    # a rate times its base is a count of people as well
    rates = out["kpi"].isin([name for name, spec in cat.items() if spec["unit"] == "rate"])
    for part in (rates & (out["business_unit"] != "All"), rates & (out["business_unit"] == "All")):
        d = out[part]
        small = small_rates(d["value"], d["base"], [d["kpi"], d["month"]])
        out.loc[small.index[small], "suppressed"] = True
        out.loc[small.index[small], "value"] = None
    out["base"] = round_base(out["base"])
    return (
        out[["kpi", "month", "business_unit", "value", "base", "suppressed"]]
        .sort_values(["kpi", "business_unit", "month"])
        .reset_index(drop=True)
    )


def latest(kpis: pd.DataFrame) -> pd.DataFrame:
    """Latest month per KPI and unit, with the value a year earlier for a year-on-year change."""
    last = kpis["month"].max()
    prev = last - pd.DateOffset(years=1)
    now = kpis[kpis["month"] == last].set_index(["kpi", "business_unit"])["value"]
    before = kpis[kpis["month"] == prev].set_index(["kpi", "business_unit"])["value"]
    out = pd.DataFrame({"value": now, "value_last_year": before.reindex(now.index)}).reset_index()
    out["change"] = out["value"] - out["value_last_year"]
    out["month"] = last
    return out


def run(db: Path = WAREHOUSE, out: Path = OUTPUTS) -> pd.DataFrame:
    out.mkdir(parents=True, exist_ok=True)
    kpis = compute(db)
    kpis.to_parquet(out / "kpi_unit_month.parquet", index=False)
    return kpis
