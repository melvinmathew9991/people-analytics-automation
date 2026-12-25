"""Read-only API over the published, aggregated outputs. Team level only; no endpoint returns a person.

Run: ``uvicorn pa.api:app``. Every endpoint except /health needs the ``X-API-Key`` header to match
the PA_API_KEY environment variable; if PA_API_KEY is unset the API refuses all data requests.
"""

from __future__ import annotations

import json
import os
import secrets
from functools import lru_cache
from pathlib import Path
from typing import Any

import pandas as pd
from fastapi import Depends, FastAPI, HTTPException, Security
from fastapi.security import APIKeyHeader

from pa.config import OUTPUTS
from pa.kpis import catalogue, latest

app = FastAPI(
    title="People Analytics API", version="1.0.0", description="Aggregated, synthetic-data people metrics. Team level only."
)
_key_header = APIKeyHeader(name="X-API-Key", auto_error=False)


def outputs_dir() -> Path:
    return Path(os.environ.get("PA_OUTPUTS", OUTPUTS))


def require_key(key: str | None = Security(_key_header)) -> None:
    expected = os.environ.get("PA_API_KEY")
    if not expected:
        raise HTTPException(503, "API key not configured on the server")
    if not key or not secrets.compare_digest(key, expected):
        raise HTTPException(401, "missing or invalid API key")


@lru_cache(maxsize=8)
def _parquet(path: str, mtime: float) -> pd.DataFrame:  # mtime in the key refreshes the cache after a rebuild
    return pd.read_parquet(path)


def data_quality() -> bool | None:
    dq = outputs_dir() / "dq_report.json"
    return json.loads(dq.read_text()).get("passed") if dq.exists() else None


def load(name: str) -> pd.DataFrame:
    if data_quality() is not True:  # after a failed run the files on disk are from an earlier one
        raise HTTPException(503, "the latest run did not pass its data-quality checks; no data is served")
    path = outputs_dir() / name
    if not path.exists():
        raise HTTPException(503, f"{name} has not been produced yet")
    return _parquet(str(path), path.stat().st_mtime)


def _clean(records: list[dict[str, Any]]) -> list[dict[str, Any]]:
    return [{k: (None if pd.isna(v) else v) for k, v in r.items()} for r in records]


def _units() -> list[str]:
    return sorted(load("kpi_unit_month.parquet")["business_unit"].unique().tolist())


@app.get("/health")
def health() -> dict[str, Any]:
    return {"status": "ok", "data_quality_passed": data_quality(), "synthetic_data": True}


@app.get("/kpis", dependencies=[Depends(require_key)])
def kpi_catalogue() -> dict[str, Any]:
    return {name: {k: v for k, v in spec.items() if k != "sql"} for name, spec in catalogue().items()}


@app.get("/kpis/{business_unit}", dependencies=[Depends(require_key)])
def kpis_for_unit(business_unit: str) -> dict[str, Any]:
    if business_unit not in _units():
        raise HTTPException(404, f"unknown business unit; use one of {_units()}")
    lat = latest(load("kpi_unit_month.parquet"))
    rows = lat[lat["business_unit"] == business_unit][["kpi", "value", "value_last_year", "change"]]
    month = pd.Timestamp(lat["month"].iloc[0]).strftime("%Y-%m")
    return {"business_unit": business_unit, "month": month, "kpis": _clean(rows.to_dict("records"))}


@app.get("/attrition-risk/{business_unit}", dependencies=[Depends(require_key)])
def attrition_risk(business_unit: str) -> dict[str, Any]:
    risk = load("attrition_team_risk.parquet")
    rows = risk if business_unit == "All" else risk[risk["business_unit"] == business_unit]
    if rows.empty:
        raise HTTPException(404, "unknown business unit")
    cols = ["org_unit", "headcount", "expected_exits_6m", "expected_rate_6m", "band", "top_drivers", "as_of"]
    return {"business_unit": business_unit, "grain": "team", "teams": _clean(rows[cols].to_dict("records"))}
