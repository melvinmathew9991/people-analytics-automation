"""Hiring funnel and hiring-source quality: process-level outcomes, never a score for any applicant."""

from __future__ import annotations

from pathlib import Path

import duckdb
import pandas as pd

from pa.config import MIN_CELL, OUTPUTS, WAREHOUSE
from pa.suppress import small_rates, suppress, suppress_counts


def run(db: Path = WAREHOUSE, out: Path = OUTPUTS) -> dict[str, pd.DataFrame]:
    con = duckdb.connect(str(db), read_only=True)
    try:
        funnel = con.execute("""
            SELECT year(applied_date) AS year, source, count(*) AS applications,
                   count(*) FILTER (WHERE reached_screen) AS screened, count(*) FILTER (WHERE reached_interview) AS interviewed,
                   count(*) FILTER (WHERE reached_offer) AS offered, count(*) FILTER (WHERE hired) AS hired
            FROM fct_application WHERE NOT internal_fill GROUP BY ALL ORDER BY year, source""").df()
        quality = con.execute("SELECT * FROM mart_source_quality ORDER BY retention_1y DESC").df()
    finally:
        con.close()
    funnel = suppress_counts(funnel, ["applications", "screened", "interviewed", "offered", "hired"], ["year"])
    refused = funnel["offered"] - funnel["hired"]
    funnel.loc[refused.between(1, MIN_CELL - 1), "offered"] = None  # otherwise the few refusals could be worked out
    funnel["application_to_hire"] = funnel["hired"] / funnel["applications"]
    funnel["offer_acceptance"] = funnel["hired"] / funnel["offered"].where(funnel["offered"] > 0)
    for rate, base in (("retention_90d", "hires_observed_90d"), ("retention_1y", "hires_observed_1y")):
        quality.loc[small_rates(quality[rate], quality[base]), rate] = None  # few leavers, or few who stayed
    quality = suppress(quality, "hires_observed_90d", ["retention_90d"]).drop(columns="suppressed")
    quality = suppress(quality, "hires_observed_1y", ["retention_1y"])
    quality = suppress(quality.drop(columns="suppressed"), "rated_hires", ["avg_first_rating"])
    for col in ("hires", "hires_observed_90d", "hires_observed_1y", "rated_hires"):
        quality[col] = quality[col].astype("Int64").mask(quality[col].between(1, MIN_CELL - 1))
    funnel.to_parquet(out / "funnel_by_source.parquet", index=False)
    quality.to_parquet(out / "source_quality.parquet", index=False)
    return {"funnel": funnel, "quality": quality}
