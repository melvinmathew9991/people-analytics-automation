"""Read-only API over the published, aggregated outputs. Team level only; no endpoint returns a person.

Run: ``uvicorn pa.api:app``. Data endpoints need the ``X-API-Key`` header to match the PA_API_KEY environment variable; if
PA_API_KEY is unset the API refuses all data requests. /health and /ready are open and hold no data.
"""

from __future__ import annotations

import json
import logging
import os
import secrets
import time
import uuid
from collections.abc import Awaitable, Callable
from datetime import date
from functools import lru_cache
from pathlib import Path
from typing import Any, Literal

import pandas as pd
from fastapi import APIRouter, Depends, FastAPI, HTTPException, Request, Response, Security
from fastapi.responses import JSONResponse
from fastapi.security import APIKeyHeader
from pydantic import BaseModel

from pa.config import OUTPUTS
from pa.kpis import catalogue, latest
from pa.logs import json_handler

log = logging.getLogger("pa.api")
KPIS, RISK = "kpi_unit_month.parquet", "attrition_team_risk.parquet"
PROBES = ("/health", "/ready")  # called every few seconds by the host: not limited and not in the audit log
DOCS = ("/docs", "/openapi.json")
DEFAULT_RATE_LIMIT = 120  # requests a minute from one address
HEADERS = {
    "X-Content-Type-Options": "nosniff",
    "Referrer-Policy": "no-referrer",
    "Cache-Control": "no-store",
    "Content-Security-Policy": "default-src 'none'; frame-ancestors 'none'",
}


# ---------------------------------------------------------------- responses
class Health(BaseModel):
    status: Literal["ok"]
    data_quality_passed: bool | None
    synthetic_data: bool | None  # null: the published run has no manifest that says so


class Ready(BaseModel):
    ready: bool
    run_id: str | None
    checks: dict[str, bool]


class KpiDefinition(BaseModel):
    label: str
    definition: str
    unit: str
    better: Literal["higher", "lower", "none"]
    owner: str
    grain: str


class KpiValue(BaseModel):
    """A hidden or missing value is null."""

    kpi: str
    value: float | None
    value_last_year: float | None
    change: float | None


class UnitKpis(BaseModel):
    business_unit: str
    month: str
    kpis: list[KpiValue]


class TeamRisk(BaseModel):
    org_unit: str
    headcount: int | None
    expected_exits_6m: float | None
    expected_rate_6m: float | None
    band: Literal["high", "watch", "normal"] | None
    top_drivers: str | None
    as_of: date


class UnitRisk(BaseModel):
    business_unit: str
    grain: Literal["team"]
    teams: list[TeamRisk]


class Error(BaseModel):
    detail: str


ERRORS: dict[int | str, dict[str, Any]] = {
    401: {"model": Error, "description": "Key missing or wrong"},
    429: {"model": Error, "description": "Too many requests; see the Retry-After header"},
    503: {"model": Error, "description": "No checked results to serve, or no key set on the server"},
}
UNKNOWN_UNIT: dict[int | str, dict[str, Any]] = {404: {"model": Error, "description": "Unknown business unit"}}


# ---------------------------------------------------------------- published files
def outputs_dir() -> Path:
    return Path(os.environ.get("PA_OUTPUTS", OUTPUTS))


@lru_cache(maxsize=8)
def _parquet(path: str, mtime: float) -> pd.DataFrame:  # mtime in the key refreshes the cache after a rebuild
    return pd.read_parquet(path)


@lru_cache(maxsize=2)
def _latest(path: str, mtime: float) -> pd.DataFrame:
    return latest(_parquet(path, mtime))


def data_quality() -> bool | None:
    dq = outputs_dir() / "dq_report.json"
    return json.loads(dq.read_text()).get("passed") if dq.exists() else None


def load(name: str, read: Callable[[str, float], pd.DataFrame] = _parquet) -> pd.DataFrame:
    if data_quality() is not True:  # after a failed run the files on disk are from an earlier one
        raise HTTPException(503, "the latest run did not pass its data-quality checks; no data is served")
    path = outputs_dir() / name
    if not path.exists():
        raise HTTPException(503, f"{name} has not been produced yet")
    return read(str(path), path.stat().st_mtime)


def _readable(name: str, read: Callable[[str, float], pd.DataFrame] = _parquet) -> bool:
    try:
        return not load(name, read).empty
    except (HTTPException, OSError, ValueError, KeyError):
        return False


def _manifest(key: str) -> Any:
    return json.loads((outputs_dir() / "manifest.json").read_text())[key]


def _published_run() -> str | None:
    try:
        return str(_manifest("run_id"))
    except (OSError, ValueError, KeyError):
        return None


def _simulated() -> bool | None:
    try:
        return _manifest("simulation") is not None
    except (OSError, ValueError, KeyError):
        return None


def _clean(records: list[dict[str, Any]]) -> list[dict[str, Any]]:
    return [{k: (None if pd.isna(v) else v) for k, v in r.items()} for r in records]


# ---------------------------------------------------------------- endpoints
def require_key(key: str | None = Security(APIKeyHeader(name="X-API-Key", auto_error=False))) -> None:
    expected = os.environ.get("PA_API_KEY")
    if not expected:
        raise HTTPException(503, "API key not configured on the server")
    if not key or not secrets.compare_digest(key.encode(), expected.encode()):  # bytes: text with an accent would raise
        raise HTTPException(401, "missing or invalid API key")


probes = APIRouter()
data = APIRouter(dependencies=[Depends(require_key)], responses=ERRORS)


@probes.get("/health")
def health() -> Health:
    """The process is up. A host restarts the container when this fails."""
    return Health(status="ok", data_quality_passed=data_quality(), synthetic_data=_simulated())


@probes.get("/ready", responses={503: {"model": Ready, "description": "Not ready; the failed check is false"}})
def ready(response: Response) -> Ready:
    """Data requests will be answered. A host sends traffic only while this passes."""
    checks = {
        "api_key_set": bool(os.environ.get("PA_API_KEY")),
        "kpis": _readable(KPIS, _latest),
        "attrition_risk": _readable(RISK),
    }
    if not all(checks.values()):
        response.status_code = 503
    return Ready(ready=all(checks.values()), run_id=_published_run(), checks=checks)


@data.get("/kpis")
def kpi_catalogue() -> dict[str, KpiDefinition]:
    return {name: KpiDefinition.model_validate(spec) for name, spec in _catalogue().items()}


@lru_cache(maxsize=1)
def _catalogue() -> dict[str, dict[str, str]]:  # part of the code, so it cannot change while the server runs
    return catalogue()


@data.get("/kpis/{business_unit}", responses=UNKNOWN_UNIT)
def kpis_for_unit(business_unit: str) -> UnitKpis:
    lat = load(KPIS, _latest)
    rows = lat[lat["business_unit"] == business_unit]
    if rows.empty:
        raise HTTPException(404, f"unknown business unit; use one of {sorted(lat['business_unit'].unique())}")
    values = _clean(rows[["kpi", "value", "value_last_year", "change"]].to_dict("records"))
    month = pd.Timestamp(rows["month"].iloc[0]).strftime("%Y-%m")
    return UnitKpis(business_unit=business_unit, month=month, kpis=[KpiValue(**v) for v in values])


@data.get("/attrition-risk/{business_unit}", responses=UNKNOWN_UNIT)
def attrition_risk(business_unit: str) -> UnitRisk:
    risk = load(RISK)
    rows = risk if business_unit == "All" else risk[risk["business_unit"] == business_unit]
    if rows.empty:
        raise HTTPException(404, "unknown business unit")
    teams = _clean(rows[list(TeamRisk.model_fields)].to_dict("records"))
    return UnitRisk(business_unit=business_unit, grain="team", teams=[TeamRisk(**t) for t in teams])


# ---------------------------------------------------------------- limits, audit log and headers
class RateLimit:
    """Requests per address in each clock minute. Held in memory, so each copy of the server counts on its own.

    Only touched from the event loop, so it needs no lock. It is emptied every minute, so it cannot grow without end.
    """

    def __init__(self, per_minute: int, clock: Callable[[], float] = time.time) -> None:
        if per_minute < 1:
            raise ValueError("PA_RATE_LIMIT must be 1 or more")
        self.per_minute, self.clock = per_minute, clock
        self.minute, self.seen = -1, dict[str, int]()

    def wait(self, client: str) -> int:
        """Count one request. 0 if it may go on, otherwise the seconds until the next minute."""
        minute, second = divmod(int(self.clock()), 60)
        if minute != self.minute:
            self.minute, self.seen = minute, {}
        self.seen[client] = self.seen.get(client, 0) + 1
        return 0 if self.seen[client] <= self.per_minute else 60 - second


def _audit(request: Request, request_id: str, client: str, status: int, started: float) -> None:
    """Who asked for what and when. The path is typed by the caller and could hold anything, so only known values are logged."""
    route = getattr(request.scope.get("route"), "path", None)
    fields = {
        "request_id": request_id,
        "client": client,
        "method": request.method,
        "route": route,
        "business_unit": request.path_params.get("business_unit") if status == 200 else None,
        "status": status,
        "duration_ms": round((time.perf_counter() - started) * 1000, 1),
        "published_run": _published_run() if status == 200 else None,
    }
    log.info("data request", extra={"fields": fields})


def create_app(clock: Callable[[], float] = time.time) -> FastAPI:
    show_docs = os.environ.get("PA_API_DOCS") == "1"
    limit = RateLimit(int(os.environ.get("PA_RATE_LIMIT", DEFAULT_RATE_LIMIT)), clock)
    app = FastAPI(
        title="People Analytics API",
        version="1.1.0",
        description="Aggregated people metrics. Team level only.",
        docs_url=DOCS[0] if show_docs else None,
        redoc_url=None,
        openapi_url=DOCS[1] if show_docs else None,
    )
    app.include_router(probes)
    app.include_router(data)

    @app.middleware("http")
    async def guard(request: Request, call_next: Callable[[Request], Awaitable[Response]]) -> Response:
        started, request_id = time.perf_counter(), uuid.uuid4().hex
        path, client = request.url.path, request.client.host if request.client else "unknown"
        wait = 0 if path in PROBES else limit.wait(client)
        response: Response
        if wait:  # before the key is checked, so it also slows down guessing the key
            response = JSONResponse({"detail": "too many requests"}, 429, {"Retry-After": str(wait)})
        else:
            try:
                response = await call_next(request)
            except Exception:
                log.exception("request failed", extra={"fields": {"request_id": request_id}})
                response = JSONResponse({"detail": "internal error"}, 500)
        response.headers["X-Request-ID"] = request_id
        for name, value in HEADERS.items():
            if not (name == "Content-Security-Policy" and path in DOCS and show_docs):  # the docs page loads scripts
                response.headers[name] = value
        if path not in PROBES:
            _audit(request, request_id, client, response.status_code, started)
        return response

    return app


def _log_as_json() -> None:
    """All server lines as JSON. The audit log replaces uvicorn's request log, which would repeat paths as typed."""
    handler = json_handler()
    for name in ("pa.api", "uvicorn"):
        logging.getLogger(name).handlers = [handler]
    log.setLevel(logging.INFO)
    logging.getLogger("uvicorn.access").disabled = True


_log_as_json()
app = create_app()
