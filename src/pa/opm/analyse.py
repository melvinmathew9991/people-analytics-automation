"""OPM real-data track: warehouse, data-quality checks, KPIs, segment attrition and the forecast test.

Everything here works on counts. Published tables follow the rule in ``pa.suppress``, as the synthetic track does.
"""

from __future__ import annotations

import json
import logging
import re
from pathlib import Path
from typing import Any

import duckdb
import numpy as np
import pandas as pd

from pa.config import MIN_CELL, OUTPUTS, SQL_DIR, WAREHOUSE
from pa.models import forecast
from pa.opm import source
from pa.publish import staged
from pa.suppress import round_base, small_parts
from pa.warehouse import sql_path

log = logging.getLogger(__name__)

OPM_DB = WAREHOUSE.with_name("opm.duckdb")
OPM_OUT = OUTPUTS / "opm"
OPM_SQL = SQL_DIR / "opm"
# segment values that are not a real group; left out of the segment rate table and counted in the DQ report
NOT_A_SEGMENT = ("UNKNOWN", "Unknown", "INVALID", "NO DATA REPORTED", "UNSPECIFIED")
FORECAST_MIN_HEADCOUNT = 10_000  # departments large enough for a stable monthly series
ATTRIBUTION = (
    "Source: U.S. Office of Personnel Management, Federal Workforce Data (https://data.opm.gov), "
    "EHRI Status and Dynamics record-level files, reduced to counts by this project."
)


class OPMQualityError(RuntimeError):
    """A blocking data-quality check failed; nothing is published."""


def build(agg_dir: Path, db: Path, start: str, end: str) -> dict[str, int]:
    """Run sql/opm/*.sql in order into a fresh database, then swap it in atomically."""
    db.parent.mkdir(parents=True, exist_ok=True)
    tmp = db.with_suffix(".building.duckdb")
    tmp.unlink(missing_ok=True)
    con = duckdb.connect(str(tmp))
    try:
        for path in sorted(OPM_SQL.glob("*.sql")):
            sql = path.read_text().replace("{agg}", sql_path(agg_dir)).replace("{start}", start).replace("{end}", end)
            con.execute(sql)
        tables = [r[0] for r in con.execute("SELECT table_name FROM information_schema.tables").fetchall()]
        counts = {t: int(con.execute(f'SELECT count(*) FROM "{t}"').fetchone()[0]) for t in tables}  # type: ignore[index]  # nosec B608 # table names from the database itself
    finally:
        con.close()
    tmp.replace(db)
    return counts


def _months(start: str, end: str) -> list[str]:
    return [p.strftime("%Y-%m") for p in pd.period_range(start, end, freq="M")]


def quality(db: Path, agg_dir: Path, start: str, end: str) -> dict[str, Any]:
    metas = [json.loads(p.read_text()) for p in agg_dir.glob("meta_*.json")]
    metas = [m for m in metas if start <= f"{m['year']}-{m['month']:02d}" <= end]
    have = {(m["dataset"], f"{m['year']}-{m['month']:02d}") for m in metas}
    missing = [f"{d} {m}" for d in source.DATASETS for m in _months(start, end) if (d, m) not in have]
    bad = sum(int(m["rows_bad_count"]) for m in metas)
    con = duckdb.connect(str(db), read_only=True)
    try:
        rec = con.execute("""
            WITH t AS (SELECT month, sum(headcount) hc, sum(accessions) acc, sum(separations) sep
                       FROM mart_opm_dept_month GROUP BY 1)
            SELECT month, hc, hc - lag(hc) OVER (ORDER BY month) AS change, acc - sep AS net_flow
            FROM t ORDER BY month""").df()
        unknown = con.execute("""SELECT sum(headcount) FILTER (WHERE department = 'UNKNOWN' OR occupational_category IN ('UNKNOWN', 'INVALID'))
                                        / sum(headcount) FROM stg_opm_stock""").fetchone()[0]  # type: ignore[index]
        imputed, still_unknown, sep_total = con.execute(f"""
            SELECT sum(n) FILTER (WHERE occ_imputed), sum(n) FILTER (WHERE occupational_category IN {NOT_A_SEGMENT}), sum(n)
            FROM stg_opm_flows WHERE flow = 'separation'""").fetchone()  # type: ignore[misc]  # nosec B608 # a constant list
        impure = con.execute("SELECT count(*) FROM ref_opm_series_category WHERE purity < 0.95").fetchone()[0]  # type: ignore[index]
    finally:
        con.close()
    rec = rec.dropna(subset=["change"])
    rec["gap_pct_of_headcount"] = 100 * (rec["change"] - rec["net_flow"]).abs() / rec["hc"]
    worst = rec.loc[rec["gap_pct_of_headcount"].idxmax()] if len(rec) else None
    checks = [
        {"check": "every_month_present", "blocking": True, "passed": not missing,
         "description": "Employment, accessions and separations file present for every month in the window",
         "detail": missing[:20]},
        {"check": "counts_parse", "blocking": True, "passed": bad == 0,
         "description": "Every record's count field parses as an integer", "failing_rows": bad},
        {"check": "schema_contract", "blocking": True, "passed": True,
         "description": "Every file has the required columns (enforced at download; a breach stops the fetch)"},
        {"check": "stock_flow_reconciliation", "blocking": False,
         "passed": bool(len(rec) and rec["gap_pct_of_headcount"].median() < 0.5),
         "description": "Month-on-month headcount change vs accessions minus separations (median gap under 0.5% of headcount)",
         "median_gap_pct": round(float(rec["gap_pct_of_headcount"].median()), 3) if len(rec) else None,
         "worst_month": None if worst is None else str(pd.Timestamp(worst["month"]).date()),
         "worst_gap_pct": None if worst is None else round(float(worst["gap_pct_of_headcount"]), 3)},
        {"check": "unknown_codes", "blocking": False, "passed": float(unknown or 0) < 0.01,
         "description": "Share of headcount with unknown department or invalid occupational category under 1%",
         "share": round(float(unknown or 0), 5)},
        {"check": "separation_category_known", "blocking": False,
         "passed": float(still_unknown or 0) / float(sep_total or 1) < 0.02,
         "description": "Separations with an occupational category after filling OPM's 'NO DATA REPORTED' from the series code "
                        "(under 2% still unknown)",
         "share_imputed": round(float(imputed or 0) / float(sep_total or 1), 4),
         "share_still_unknown": round(float(still_unknown or 0) / float(sep_total or 1), 4),
         "ambiguous_series": int(impure)},
    ]  # fmt: skip
    return {"passed": all(c["passed"] for c in checks if c["blocking"]), "checks": checks}


KPI_SQL = """
WITH u AS (
    SELECT month, coalesce(department, 'All') AS unit, sum(headcount) hc, sum(new_hires) hires, sum(quits) quits,
           sum(retirements) ret, sum(rif_or_termination) rif, sum(separations - transfers_out) sep, sum(drp_separations) drp
    FROM mart_opm_dept_month GROUP BY GROUPING SETS ((month, department), (month))
), w AS (
    SELECT *, avg(hc) OVER w12 AS hc12, count(*) OVER w12 AS n12, sum(quits) OVER w12 AS quits12, sum(ret) OVER w12 AS ret12,
           sum(rif) OVER w12 AS rif12, sum(sep) OVER w12 AS sep12, sum(drp) OVER w12 AS drp12, sum(hires) OVER w12 AS hires12,
           lag(hc, 12) OVER (PARTITION BY unit ORDER BY month) AS hc_ly
    FROM u WINDOW w12 AS (PARTITION BY unit ORDER BY month ROWS 11 PRECEDING)
)
SELECT month, unit, hc, hc12, hc_ly, n12 = 12 AS full_year, hires12, quits12, ret12, rif12, sep12, drp12 FROM w ORDER BY unit, month
"""
# KPI: (count of people behind it, divide by average headcount?)
KPI_COUNTS = {
    "new_hires_12m": ("hires12", False),
    "quit_rate_12m": ("quits12", True),
    "retirement_rate_12m": ("ret12", True),
    "rif_or_termination_rate_12m": ("rif12", True),
    "separation_rate_12m": ("sep12", True),
    "drp_separations_12m": ("drp12", False),
}
KPI_DEFINITIONS = {
    "headcount": "On-board employees in the monthly snapshot.",
    "new_hires_12m": "New-hire accessions (competitive, excepted and SES appointments) in the trailing 12 months.",
    "quit_rate_12m": "Quits in the trailing 12 months over average monthly headcount.",
    "retirement_rate_12m": "Voluntary, early-out and other retirements in the trailing 12 months over average headcount.",
    "rif_or_termination_rate_12m": "Reductions in force and terminations (incl. expired appointments), trailing 12 months, over average headcount.",
    "separation_rate_12m": "All separations except transfers to another agency, trailing 12 months, over average headcount.",
    "drp_separations_12m": "Separations flagged as Deferred Resignation Program, trailing 12 months.",
    "net_change_12m": "Headcount now minus headcount 12 months earlier.",
}


def kpis(db: Path) -> pd.DataFrame:
    con = duckdb.connect(str(db), read_only=True)
    try:
        w = con.execute(KPI_SQL).df()
    finally:
        con.close()
    w["month"] = pd.to_datetime(w["month"])
    # the federal total is the sum of the departments, so hide a second department wherever only one is hidden
    level = w.assign(level=w["unit"] == "All")
    hidden = small_parts(level, "sep12", ["quits12", "ret12", "rif12"], ["month", "level"])
    for c in ("hc", "hires12", "drp12"):
        hidden[c] = small_parts(level, c, [], ["month", "level"])[c]
    few = w["hc12"] < MIN_CELL
    parts = [("headcount", w["hc"], hidden["hc"] | (w["hc"] < MIN_CELL), w["hc"])]
    for kpi, (count, is_rate) in KPI_COUNTS.items():
        value = (w[count] / w["hc12"] if is_rate else w[count]).where(w["full_year"])
        parts.append((kpi, value, hidden[count] | few, w["hc12"]))
    # headcount now less the change is headcount a year ago, so both must be publishable
    a_year_ago = hidden["hc"].groupby(w["unit"]).shift(12, fill_value=False)
    parts.append(("net_change_12m", w["hc"] - w["hc_ly"], hidden["hc"] | a_year_ago | (w["hc"] < MIN_CELL), w["hc"]))
    frames = [
        w[["month", "unit"]].assign(
            kpi=kpi, value=value.astype("float64").mask(hide), base=round_base(base.mask(hide)), suppressed=hide
        )
        for kpi, value, hide, base in parts
    ]
    return pd.concat(frames).sort_values(["kpi", "unit", "month"]).reset_index(drop=True)


def wilson(k: np.ndarray, n: np.ndarray, z: float = 1.96) -> tuple[np.ndarray, np.ndarray]:
    """95% Wilson interval for a rate k/n (n may be fractional: an average headcount)."""
    p = np.where(n > 0, k / np.where(n > 0, n, 1), np.nan)
    den = 1 + z**2 / n
    centre = (p + z**2 / (2 * n)) / den
    half = z * np.sqrt(p * (1 - p) / n + z**2 / (4 * n**2)) / den
    return centre - half, centre + half


def segments(db: Path) -> pd.DataFrame:
    """Quit and separation rates by segment, for the latest 12 months and the 12 months before."""
    con = duckdb.connect(str(db), read_only=True)
    try:
        seg = con.execute("SELECT * FROM mart_opm_segment_month").df()
    finally:
        con.close()
    seg = seg[~seg["segment"].isin(NOT_A_SEGMENT)]
    seg["month"] = pd.to_datetime(seg["month"])
    last = seg["month"].max()
    rows = []
    for label, hi in (("latest_12m", last), ("prior_12m", last - pd.DateOffset(months=12))):
        win = seg[(seg["month"] > hi - pd.DateOffset(months=12)) & (seg["month"] <= hi)]
        if win["month"].nunique() < 12:
            continue
        g = win.groupby(["dimension", "segment"], as_index=False).agg(
            avg_headcount=("headcount", "mean"), quits=("quits", "sum"), separations=("separations", "sum")
        )
        g["period"], g["period_end"] = label, hi.date().isoformat()
        rows.append(g)
    out = pd.concat(rows, ignore_index=True)
    for col in ("quits", "separations"):
        rate = col.removesuffix("s") + "_rate"
        out[rate] = out[col] / out["avg_headcount"]
        lo, hi = wilson(out[col].to_numpy(float), out["avg_headcount"].to_numpy(float))
        out[f"{rate}_ci_low"], out[f"{rate}_ci_high"] = lo, hi
    hidden = small_parts(out, "separations", ["quits"], ["dimension", "period"])
    few = out["avg_headcount"] < MIN_CELL
    for col in ("quits", "separations"):
        rate = col.removesuffix("s") + "_rate"
        out[col] = out[col].astype("float64")
        out.loc[hidden[col] | few, [col, rate, f"{rate}_ci_low", f"{rate}_ci_high"]] = np.nan
    out.loc[few, "avg_headcount"] = np.nan
    out["suppressed"] = few | hidden.any(axis=1)
    return out


def forecast_test(db: Path) -> tuple[dict[str, Any], pd.DataFrame]:
    """The synthetic track's forecast evaluation, run unchanged on real department headcount."""
    con = duckdb.connect(str(db), read_only=True)
    try:
        df = con.execute(f"""
            WITH big AS (SELECT department FROM mart_opm_dept_month GROUP BY 1 HAVING min(headcount) >= {FORECAST_MIN_HEADCOUNT})
            SELECT month, department AS business_unit, headcount FROM mart_opm_dept_month WHERE department IN (SELECT department FROM big)
            UNION ALL
            SELECT month, 'All', sum(headcount) FROM mart_opm_dept_month GROUP BY 1
            ORDER BY 2, 1""").df()  # nosec B608 # a constant number
    finally:
        con.close()
    n_months = df["month"].nunique()
    if n_months < forecast.FIRST_ORIGIN + forecast.HORIZON:
        return {"skipped": f"needs at least {forecast.FIRST_ORIGIN + forecast.HORIZON} months, have {n_months}"}, pd.DataFrame()
    ev = forecast.evaluate(df)
    months = sorted(df["month"].unique())
    ev["origin_month"] = [pd.Timestamp(months[o]).strftime("%Y-%m") for o in ev["origin"]]
    summary = ev.groupby("model")["mase"].agg(["mean", "median"]).round(3).sort_values("mean")
    by_unit = ev.pivot_table(index="business_unit", columns="model", values="mase", aggfunc="mean").round(3)
    result = {
        "horizon_months": forecast.HORIZON,
        "origins": int(ev["origin"].nunique()),
        "series": sorted(df["business_unit"].unique().tolist()),
        "mean_mase": summary["mean"].to_dict(),
        "median_mase": summary["median"].to_dict(),
        "best_model": summary.index[0],
        "ets_beats_naive_units": int((by_unit["ets_damped"] < by_unit["naive"]).sum()),
        "units": int(len(by_unit)),
        "by_unit": by_unit.to_dict("index"),
        "by_origin_month": ev.pivot_table(index="origin_month", columns="model", values="mase", aggfunc="mean")
        .round(3)
        .to_dict("index"),
    }
    return result, ev


def run(
    start: str = "2021-10",
    end: str | None = None,
    download: bool = True,
    keep_raw: bool = False,
    base: Path = source.OPM_RAW,
    db: Path = OPM_DB,
    out: Path = OPM_OUT,
) -> dict[str, Any]:
    for month in (start, end):  # these go into SQL, so nothing but a month may pass
        if month is not None and not re.fullmatch(r"\d{4}-(0[1-9]|1[0-2])", month):
            raise source.SourceError(f"month must be YYYY-MM, not {month!r}")
    if download:
        source.fetch(start, end, base, keep_raw)
    agg = base / "agg"
    stock_months = sorted({p.name.split("_")[2] for p in agg.glob("stock_employment_*.parquet")})
    if not stock_months:
        raise OPMQualityError(f"no cached OPM files in {agg}; run without --skip-download first")
    last = f"{stock_months[-1][:4]}-{stock_months[-1][4:]}"
    end = min(end, last) if end else last
    start_d, end_d = f"{start}-01", f"{end}-01"
    counts = build(agg, db, start_d, end_d)
    dq = quality(db, agg, start, end)
    if not dq["passed"]:
        report = base / "opm_dq_failed.json"
        report.write_text(json.dumps(dq, indent=2, default=str))
        failed = [c["check"] for c in dq["checks"] if c["blocking"] and not c["passed"]]
        raise OPMQualityError(f"OPM data-quality checks failed: {failed}; nothing published, see {report}")
    with staged(out) as (new,):
        return write_results(db, new, {"start": start, "end": end}, counts, dq)


def write_results(db: Path, out: Path, window: dict[str, str], counts: dict[str, int], dq: dict[str, Any]) -> dict[str, Any]:
    (out / "opm_dq_report.json").write_text(json.dumps(dq, indent=2, default=str))
    k = kpis(db)
    k.to_parquet(out / "opm_kpis.parquet", index=False)
    seg = segments(db)
    seg.to_parquet(out / "opm_segments.parquet", index=False)
    fc, _ = forecast_test(db)
    (out / "opm_forecast.json").write_text(json.dumps(fc, indent=2, default=str))
    latest = k[k["month"] == k["month"].max()]
    company = latest[latest["unit"] == "All"].set_index("kpi")["value"]
    summary = {
        "source": ATTRIBUTION,
        "window": window,
        "tables": counts,
        "data_quality_passed": dq["passed"],
        "kpi_definitions": KPI_DEFINITIONS,
        "latest_month": str(k["month"].max().date()),
        "latest_federal": {kpi: (None if pd.isna(v) else round(float(v), 4)) for kpi, v in company.items()},
        "forecast_best_model": fc.get("best_model"),
    }
    (out / "opm_summary.json").write_text(json.dumps(summary, indent=2, default=str))
    return summary
