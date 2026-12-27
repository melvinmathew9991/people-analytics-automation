"""Large public files: a download that goes on where it stopped, and spreadsheets read as text."""

from __future__ import annotations

import logging
import time
import urllib.error
import urllib.request
from pathlib import Path

import duckdb
import pandas as pd

log = logging.getLogger(__name__)
HEADERS = {"User-Agent": "Mozilla/5.0 (compatible; public-data-download)"}
ATTEMPTS = 12
CHUNK = 1 << 20


class DownloadError(RuntimeError):
    """The file could not be fetched completely."""


def _append(url: str, part: Path) -> bool:
    """Fetch what is still missing from ``part``. True once the server has nothing more to send."""
    have = part.stat().st_size if part.exists() else 0
    request = urllib.request.Request(url, headers=HEADERS | ({"Range": f"bytes={have}-"} if have else {}))
    try:
        with urllib.request.urlopen(request, timeout=60) as response:  # nosec B310 # https only, checked by the caller
            resumed = response.status == 206
            expected = int(response.headers.get("Content-Length") or 0) + (have if resumed else 0)
            with part.open("ab" if resumed else "wb") as f:  # a server that ignores the range sends everything again
                while chunk := response.read(CHUNK):
                    f.write(chunk)
    except urllib.error.HTTPError as exc:
        if exc.code == 416 and have:  # nothing after the last byte we hold
            return True
        raise
    return not expected or part.stat().st_size == expected


def fetch(url: str, dest: Path) -> Path:
    """Save ``url`` as ``dest``, in as many goes as it takes. ``dest`` exists only when it is complete."""
    if not url.startswith("https://"):
        raise DownloadError(f"only https downloads are allowed: {url}")
    dest.parent.mkdir(parents=True, exist_ok=True)
    part = dest.with_name(dest.name + ".part")
    for attempt in range(1, ATTEMPTS + 1):
        try:
            if _append(url, part):
                part.replace(dest)
                return dest
            reason = "the connection closed early"
        except OSError as exc:
            reason = str(exc)
        log.warning("%s: %s (attempt %s of %s)", dest.name, reason, attempt, ATTEMPTS)
        time.sleep(min(2**attempt, 30))
    raise DownloadError(f"{url}: not complete after {ATTEMPTS} attempts")


def read_xlsx(path: Path, sheet: str | None = None) -> pd.DataFrame:
    """A worksheet as text, read by DuckDB's own extension (fetched by DuckDB the first time)."""
    con = duckdb.connect()
    try:
        con.execute("SET enable_progress_bar = false; INSTALL excel; LOAD excel")
        which = ", sheet = ?" if sheet else ""
        return con.execute(
            f"SELECT * FROM read_xlsx(?, all_varchar = true, header = true{which})",  # nosec B608 # fixed text
            [str(path), sheet] if sheet else [str(path)],
        ).df()
    except duckdb.Error as exc:
        raise DownloadError(f"{path.name}: {exc}") from exc
    finally:
        con.close()
