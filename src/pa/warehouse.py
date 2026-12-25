"""Builds the DuckDB warehouse by running the versioned SQL files in order."""

from __future__ import annotations

from pathlib import Path

import duckdb

from pa.config import CLEAN, SQL_DIR, WAREHOUSE


class WarehouseError(RuntimeError):
    """Raised when a SQL file fails; the message names the file."""


def build(clean: Path = CLEAN, db: Path = WAREHOUSE, sql_dir: Path = SQL_DIR) -> dict[str, int]:
    db.parent.mkdir(parents=True, exist_ok=True)
    tmp = db.with_suffix(".building.duckdb")
    tmp.unlink(missing_ok=True)
    con = duckdb.connect(str(tmp))
    try:
        for path in sorted(sql_dir.glob("*.sql")):
            sql = path.read_text().replace("{clean}", clean.as_posix())
            try:
                con.execute(sql)
            except duckdb.Error as exc:
                raise WarehouseError(f"{path.name}: {exc}") from exc
        tables = [r[0] for r in con.execute("SELECT table_name FROM information_schema.tables").fetchall()]
        counts = {t: int(con.execute(f'SELECT count(*) FROM "{t}"').fetchone()[0]) for t in tables}  # type: ignore[index]
    finally:
        con.close()
    tmp.replace(db)  # atomic swap: a failed build never replaces a good warehouse
    return counts


def connect(db: Path = WAREHOUSE, read_only: bool = True) -> duckdb.DuckDBPyConnection:
    return duckdb.connect(str(db), read_only=read_only)
