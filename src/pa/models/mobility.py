"""Internal mobility: promotion rates and the promotion gap, transfers and internal fill rate."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import duckdb
import pandas as pd
import statsmodels.formula.api as smf

from pa.config import MIN_CELL, OUTPUTS, WAREHOUSE, Planted
from pa.suppress import small_rates, suppress


def promotion_cycles(db: Path = WAREHOUSE) -> pd.DataFrame:
    """People eligible at each April cycle (active at end of March, below L6, rated) and whether promoted."""
    con = duckdb.connect(str(db), read_only=True)
    try:
        return con.execute("""
            SELECT f.pid, year(f.month) AS cycle, f.job_level, f.rating, f.months_since_promo >= 23 AS since_24m,
                   EXISTS (SELECT 1 FROM stg_job_history j
                           WHERE j.pid = f.pid AND j.event = 'Promotion'
                             AND j.effective_date BETWEEN f.month + INTERVAL 1 MONTH AND last_day(f.month + INTERVAL 1 MONTH)) AS promoted
            FROM fct_employee_month f
            WHERE month(f.month) = 3 AND f.active_end AND f.job_level < 6 AND f.rating IS NOT NULL
            ORDER BY f.person_no, cycle
        """).df()
    finally:
        con.close()


def _records(table: pd.DataFrame) -> list[dict[str, Any]]:
    t = table.round(4)
    rows: list[dict[str, Any]] = t.astype(object).where(t.notna(), None).to_dict("records")
    return rows


def run(protected: pd.DataFrame, db: Path = WAREHOUSE, out: Path = OUTPUTS, planted: Planted | None = None) -> dict[str, Any]:
    cyc = promotion_cycles(db).merge(protected[["pid", "gender"]], on="pid", how="left")
    cyc["female"] = (cyc["gender"] == "Female").astype(int)
    cyc["promoted"] = cyc["promoted"].astype(int)
    rates = (
        cyc.groupby(["cycle", "gender"])["promoted"]
        .agg(["mean", "size"])
        .reset_index()
        .rename(columns={"mean": "promotion_rate", "size": "eligible"})
    )
    fit = smf.logit(
        "promoted ~ female + C(rating) + C(job_level) + since_24m", data=cyc.assign(since_24m=cyc.since_24m.astype(int))
    ).fit(disp=False)
    lo, hi = fit.conf_int().loc["female"]
    con = duckdb.connect(str(db), read_only=True)
    try:
        fill = con.execute("""SELECT year(filled_date) AS year, avg(CAST(internal_fill AS INTEGER)) AS internal_fill_rate,
                                     count(*) AS filled FROM fct_requisition WHERE status = 'Filled' GROUP BY 1 ORDER BY 1""").df()
        transfers = con.execute("""SELECT year(effective_date) AS year, count(*) AS transfers FROM stg_job_history
                                   WHERE event = 'Transfer' GROUP BY 1 ORDER BY 1""").df()
    finally:
        con.close()
    for table, rate, base in ((rates, "promotion_rate", "eligible"), (fill, "internal_fill_rate", "filled")):
        table[rate] = table[rate].mask(small_rates(table[rate], table[base]))
    rates = suppress(rates, "eligible", ["promotion_rate", "eligible"]).drop(columns="suppressed")
    fill = suppress(fill, "filled", ["internal_fill_rate", "filled"]).drop(columns="suppressed")
    transfers["transfers"] = transfers["transfers"].mask(transfers["transfers"].between(1, MIN_CELL - 1))
    rates.to_parquet(out / "promotion_rates.parquet", index=False)
    recovery = {}
    if planted is not None:  # simulated data only: real data has no true value to compare with
        recovery = {"planted_female_log_odds": planted.promo_female, "ci_covers_planted": bool(lo <= planted.promo_female <= hi)}
    result = {
        "eligible_person_cycles": int(len(cyc)),
        "female_log_odds": round(float(fit.params["female"]), 3),
        "ci": [round(float(lo), 3), round(float(hi), 3)],
        **recovery,
        "promotion_rates": _records(rates),
        "internal_fill": _records(fill),
        "transfers": _records(transfers),
    }
    (out / "mobility.json").write_text(json.dumps(result, indent=2, default=str))
    return result
