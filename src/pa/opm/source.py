"""Download OPM FWD monthly files and reduce each one to counts straight away.

Polite by design: every file is fetched once and cached as a small aggregate; a re-run downloads only
files that are missing or have a newer version. Requests are paced, retried with back-off on 429 and
5xx, and written atomically, so an interrupted run resumes where it stopped.
"""

from __future__ import annotations

import json
import logging
import time
import urllib.error
import urllib.request
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import duckdb

from pa.config import RAW
from pa.warehouse import sql_path

log = logging.getLogger(__name__)

API = "https://data.opm.gov/api/v1/files"
DATASETS = ("employment", "accessions", "separations")
OPM_RAW = RAW / "opm"
USER_AGENT = "people-analytics-automation/1.0 (research; aggregate use only)"
PAUSE_S = 1.0
# Aggregate layout version per dataset. Bumping one re-aggregates only that dataset's cached months.
AGG_FORMAT = {"employment": 1, "accessions": 2, "separations": 2}
# OPM leaves occupational_category as "NO DATA REPORTED" on most separation records since mid-2024;
# the occupational series code is still present, so flows keep it for those rows and the warehouse
# fills the category in from a series -> category map taken from the employment snapshots.
NO_CATEGORY = "(occupational_category IS NULL OR occupational_category = 'NO DATA REPORTED')"

# Columns the aggregation needs. A missing required column stops the run (schema contract).
REQUIRED = {
    "employment": {
        "department",
        "occupational_category",
        "age_bracket",
        "length_of_service_years",
        "supervisory_status",
        "count",
    },
    "accessions": {
        "department",
        "occupational_category",
        "age_bracket",
        "length_of_service_years",
        "supervisory_status",
        "count",
        "accession_category_code",
    },
    "separations": {
        "department",
        "occupational_category",
        "age_bracket",
        "length_of_service_years",
        "supervisory_status",
        "count",
        "separation_category_code",
    },
}

LOS_BAND = """CASE WHEN try_cast(length_of_service_years AS DOUBLE) IS NULL THEN 'Unknown'
                   WHEN try_cast(length_of_service_years AS DOUBLE) < 1 THEN '<1'
                   WHEN try_cast(length_of_service_years AS DOUBLE) < 3 THEN '1-2'
                   WHEN try_cast(length_of_service_years AS DOUBLE) < 5 THEN '3-4'
                   WHEN try_cast(length_of_service_years AS DOUBLE) < 10 THEN '5-9'
                   WHEN try_cast(length_of_service_years AS DOUBLE) < 20 THEN '10-19'
                   ELSE '20+' END"""
SUPERVISORY = """CASE WHEN supervisory_status = 'ALL OTHER POSITIONS' THEN 'Non-supervisory'
                      WHEN supervisory_status IS NULL OR supervisory_status = 'INVALID' THEN 'Unknown'
                      ELSE 'Supervisor or leader' END"""
DIMS = f"""coalesce(department, 'UNKNOWN') AS department, coalesce(occupational_category, 'UNKNOWN') AS occupational_category,
           coalesce(age_bracket, 'UNKNOWN') AS age_bracket, {LOS_BAND} AS los_band, {SUPERVISORY} AS supervisory"""
# OPM separation and accession category codes -> analysis groups (codes per the FWD data dictionary)
SEPARATION_TYPE = """CASE separation_category_code
        WHEN 'SC' THEN 'quit'
        WHEN 'SD' THEN 'retirement' WHEN 'SE' THEN 'retirement' WHEN 'SG' THEN 'retirement'
        WHEN 'SH' THEN 'rif_or_termination' WHEN 'SJ' THEN 'rif_or_termination'
        WHEN 'SA' THEN 'transfer_out' WHEN 'SB' THEN 'transfer_out'
        ELSE 'other' END"""
ACCESSION_TYPE = """CASE accession_category_code
        WHEN 'AC' THEN 'new_hire' WHEN 'AD' THEN 'new_hire' WHEN 'AE' THEN 'new_hire'
        WHEN 'AA' THEN 'transfer_in' WHEN 'AB' THEN 'transfer_in'
        ELSE 'other' END"""


class SourceError(RuntimeError):
    """A file could not be listed, downloaded or read, or broke its schema contract."""


@dataclass(frozen=True)
class FileRef:
    dataset: str
    year: int
    month: int
    version: int

    @property
    def stem(self) -> str:
        return f"{self.dataset}_{self.year}{self.month:02d}_v{self.version}"

    @property
    def url(self) -> str:
        return f"{API}/{self.dataset}/{self.year}/{self.month:02d}/{self.version}/download"


def _get(url: str, dest: Path | None = None, tries: int = 5, timeout: int = 300) -> bytes | None:
    if not url.startswith("https://"):
        raise SourceError(f"only https downloads are allowed: {url}")
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    for attempt in range(1, tries + 1):
        try:
            with urllib.request.urlopen(req, timeout=timeout) as resp:  # nosec B310 # https only, checked above
                if dest is None:
                    return bytes(resp.read())
                tmp = dest.with_suffix(dest.suffix + ".part")
                with tmp.open("wb") as fh:
                    while chunk := resp.read(1 << 20):
                        fh.write(chunk)
                tmp.replace(dest)
                return None
        except urllib.error.HTTPError as exc:
            if exc.code not in (429, 500, 502, 503, 504) or attempt == tries:
                raise SourceError(f"{url}: HTTP {exc.code}") from exc
        except (urllib.error.URLError, TimeoutError, ConnectionError) as exc:
            if attempt == tries:
                raise SourceError(f"{url}: {exc}") from exc
        wait = 2**attempt
        log.warning("retrying %s in %ss (attempt %s of %s)", url, wait, attempt, tries)
        time.sleep(wait)
    raise SourceError(f"{url}: gave up")  # pragma: no cover


def list_files(dataset: str) -> list[FileRef]:
    """Current version of every monthly file OPM publishes for a dataset."""
    payload = json.loads(_get(f"{API}/{dataset}?current=true", timeout=60) or b"[]")
    return sorted(
        (FileRef(dataset, int(x["year"]), int(x["month"]), int(x["version"])) for x in payload),
        key=lambda f: (f.year, f.month),
    )


def in_window(refs: list[FileRef], start: str, end: str | None) -> list[FileRef]:
    lo = tuple(int(x) for x in start.split("-"))
    hi = tuple(int(x) for x in end.split("-")) if end else (9999, 12)
    return [r for r in refs if lo <= (r.year, r.month) <= hi]


def aggregate(raw_file: Path, ref: FileRef, agg_dir: Path) -> dict[str, Any]:
    """Reduce one raw file to counts by segment; write the aggregate and a small metadata record."""
    con = duckdb.connect()
    try:
        con.execute("SET memory_limit = '1GB'")
        src = f"read_parquet('{sql_path(raw_file)}')"
        cols = set(con.execute(f"DESCRIBE SELECT * FROM {src}").df()["column_name"])  # nosec B608 # escaped path
        missing = REQUIRED[ref.dataset] - cols
        if missing:
            raise SourceError(f"{ref.stem}: missing required columns {sorted(missing)}")
        rows, bad_count = con.execute(
            f"SELECT count(*), count(*) FILTER (WHERE try_cast(count AS BIGINT) IS NULL) FROM {src}"  # nosec B608 # escaped path
        ).fetchone()  # type: ignore[misc]
        month = f"DATE '{ref.year}-{ref.month:02d}-01'"
        n = "sum(try_cast(count AS BIGINT))"
        if ref.dataset == "employment":
            sql = f"SELECT {month} AS month, {DIMS}, {n} AS headcount FROM {src} GROUP BY ALL"  # nosec B608 # constants and escaped path
        else:
            kind = "accession" if ref.dataset == "accessions" else "separation"
            ftype = ACCESSION_TYPE if ref.dataset == "accessions" else SEPARATION_TYPE
            drp = "coalesce(drp_indicator = 'Y', FALSE)" if "drp_indicator" in cols else "FALSE"
            series = "occupational_series_code" if "occupational_series_code" in cols else "NULL"
            sql = f"""SELECT {month} AS month, '{kind}' AS flow, {ftype} AS flow_type, {drp} AS drp, {DIMS},
                             CASE WHEN {NO_CATEGORY} THEN {series} END AS occ_series, {n} AS n
                      FROM {src} GROUP BY ALL"""  # nosec B608 # constants and escaped path
        out = agg_dir / f"{'stock' if ref.dataset == 'employment' else 'flows'}_{ref.stem}.parquet"
        tmp = out.with_suffix(".part")
        con.execute(f"COPY ({sql}) TO '{sql_path(tmp)}' (FORMAT parquet)")
        tmp.replace(out)
        total = con.execute(f"SELECT {n} FROM {src}").fetchone()[0]  # type: ignore[index]  # nosec B608 # built above
        if ref.dataset == "employment" and "occupational_series_code" in cols:
            write_series_map(con, src, agg_dir / f"seriesmap_{ref.stem}.parquet")
    except duckdb.Error as exc:
        raise SourceError(f"{ref.stem}: {exc}") from exc
    finally:
        con.close()
    meta = {"file": ref.stem, "dataset": ref.dataset, "year": ref.year, "month": ref.month, "version": ref.version,
            "rows": int(rows), "rows_bad_count": int(bad_count), "total": int(total or 0), "columns": sorted(cols),
            "format": AGG_FORMAT[ref.dataset]}  # fmt: skip
    (agg_dir / f"meta_{ref.stem}.json").write_text(json.dumps(meta, indent=2))
    return meta


def write_series_map(con: duckdb.DuckDBPyConnection, src: str, dest: Path) -> None:
    """Occupational series -> category counts from an employment snapshot (where the category is recorded)."""
    tmp = dest.with_suffix(".part")
    con.execute(f"""COPY (SELECT occupational_series_code, occupational_category, sum(try_cast(count AS BIGINT)) AS n
                          FROM {src} WHERE occupational_series_code IS NOT NULL AND NOT {NO_CATEGORY}
                            AND occupational_category <> 'INVALID' GROUP BY ALL)
                    TO '{sql_path(tmp)}' (FORMAT parquet)""")  # nosec B608 # constants and escaped path
    tmp.replace(dest)


def series_map_from(raw_file: Path, agg_dir: Path) -> Path:
    """Build the series map from one record-level employment file (used once when no map is cached)."""
    dest = agg_dir / f"seriesmap_{raw_file.stem}.parquet"
    con = duckdb.connect()
    try:
        write_series_map(con, f"read_parquet('{sql_path(raw_file)}')", dest)
    finally:
        con.close()
    return dest


def is_cached(ref: FileRef, agg_dir: Path) -> bool:
    meta = agg_dir / f"meta_{ref.stem}.json"
    return meta.exists() and json.loads(meta.read_text()).get("format", 1) == AGG_FORMAT[ref.dataset]


def drop_old_versions(ref: FileRef, agg_dir: Path) -> None:
    """Remove aggregates of earlier versions of the same month once a newer version is cached."""
    prefix = f"{ref.dataset}_{ref.year}{ref.month:02d}_v"
    for p in agg_dir.glob(f"*{prefix}*"):
        if not p.name.removesuffix(".json").removesuffix(".parquet").endswith(f"_v{ref.version}"):
            p.unlink()


def fetch(start: str = "2021-10", end: str | None = None, base: Path = OPM_RAW, keep_raw: bool = False) -> dict[str, int]:
    """Download and aggregate every file in the window. Returns how many files were fetched per dataset."""
    agg_dir, raw_dir = base / "agg", base / "files"
    agg_dir.mkdir(parents=True, exist_ok=True)
    raw_dir.mkdir(parents=True, exist_ok=True)
    fetched: dict[str, int] = {}
    for dataset in DATASETS:
        refs = in_window(list_files(dataset), start, end)
        if not refs:
            raise SourceError(f"no {dataset} files between {start} and {end or 'latest'}")
        todo = [r for r in refs if not is_cached(r, agg_dir)]
        log.info("%s: %s files in window, %s to download", dataset, len(refs), len(todo))
        for i, ref in enumerate(todo, 1):
            raw_file = raw_dir / f"{ref.stem}.parquet"
            if not raw_file.exists():
                t = time.perf_counter()
                _get(ref.url, dest=raw_file)
                log.info(
                    "  [%s/%s] %s %.1f MB in %.0fs",
                    i,
                    len(todo),
                    ref.stem,
                    raw_file.stat().st_size / 1e6,
                    time.perf_counter() - t,
                )
                time.sleep(PAUSE_S)
            aggregate(raw_file, ref, agg_dir)
            drop_old_versions(ref, agg_dir)
            if not keep_raw:
                raw_file.unlink()
        fetched[dataset] = len(todo)
        if dataset == "employment" and not any(agg_dir.glob("seriesmap_*.parquet")):
            ref = refs[-1]  # aggregates cached before the series map existed: build it from the latest snapshot once
            raw_file = raw_dir / f"{ref.stem}.parquet"
            _get(ref.url, dest=raw_file)
            series_map_from(raw_file, agg_dir)
            if not keep_raw:
                raw_file.unlink()
    window = {"start": start, "end": end, "fetched_at": time.strftime("%Y-%m-%d")}
    (base / "window.json").write_text(json.dumps(window, indent=2))
    return fetched
