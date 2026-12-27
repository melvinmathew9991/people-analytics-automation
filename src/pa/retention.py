"""Deletion on time: raw exports, rows refused at ingestion, and old run folders. Limits are in config/settings.toml.

Only files this pipeline knows by name are ever deleted. The cached public data in ``data/raw/opm``, ``mcg``, ``marin``, ``fulton``, ``fevs`` and ``usajobs``
is not staff data of the organisation and is left alone.
"""

from __future__ import annotations

import shutil
from collections.abc import Iterable
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pandas as pd

from pa.config import SETTINGS
from pa.ingest import SCHEMAS

LIMITS: dict[str, int] = SETTINGS["retention"]


def _delete(paths: Iterable[Path], dry_run: bool) -> list[str]:
    gone = []
    for p in sorted(paths):
        gone.append(p.as_posix())
        if not dry_run:
            shutil.rmtree(p) if p.is_dir() else p.unlink()
    return gone


def delete_raw(raw: Path) -> list[str]:
    """Remove the raw exports. Called when a run has succeeded and nothing needs them any more."""
    return _delete((raw / n for n in SCHEMAS if (raw / n).exists()), dry_run=False)


def old_runs(runs: Path, now: datetime) -> list[Path]:
    """Run folders past their limit, by the time in their name."""
    limit = pd.Timestamp(now) - pd.DateOffset(months=LIMITS["model_months"])
    found = []
    for p in runs.glob("*T*Z"):
        started = pd.to_datetime(p.name, format="%Y%m%dT%H%M%SZ", utc=True, errors="coerce")
        if p.is_dir() and not pd.isna(started) and started < limit:
            found.append(p)
    return found


def purge(raw: Path, restricted: Path, runs: Path, now: datetime | None = None, dry_run: bool = False) -> dict[str, list[str]]:
    """Delete whatever is past its limit, whether or not a run ever succeeded. ``dry_run`` only lists it."""
    now = now or datetime.now(UTC)

    def expired(files: Iterable[Path], days: int) -> list[Path]:
        oldest = (now - timedelta(days=days)).timestamp()
        return [p for p in files if p.exists() and p.stat().st_mtime < oldest]

    return {
        "raw": _delete(expired((raw / n for n in SCHEMAS), LIMITS["raw_days"]), dry_run),
        "rejected": _delete(expired(restricted.glob("quarantine_*.csv"), LIMITS["rejected_days"]), dry_run),
        "runs": _delete(old_runs(runs, now), dry_run),
    }
