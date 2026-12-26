"""Real-data pay-equity check: Montgomery County, Maryland (USA) public employee salaries.

Source: the county's open-data portal (https://data.montgomerycountymd.gov), "Employee Salaries - YYYY"
datasets, 2019 onward: department, division, gender, base salary and grade for every active,
permanent county employee, without names. The datasets state no licence; county salaries are public
records, so this project uses them for analysis only and publishes aggregates, never rows.

The pay-equity method is the synthetic track's, unchanged (``pay_equity.gap_estimate``): within each
pay grade (the county's own job-evaluation level, i.e. "work of equal value"), the gap left after
controlling for department, with HC3 robust intervals and the 5% EU Pay Transparency Directive flag.
Grades with fewer than ``MIN_CELL`` women or men are suppressed.
"""

from __future__ import annotations

import json
import logging
import re
import time
import urllib.request
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd
import statsmodels.formula.api as smf

from pa.config import MIN_CELL, OUTPUTS, RAW
from pa.models.pay_equity import FLAG, gap_estimate
from pa.publish import staged
from pa.suppress import blank_small, is_small

log = logging.getLogger(__name__)

PORTAL = "https://data.montgomerycountymd.gov"
MCG_RAW = RAW / "mcg"
MCG_OUT = OUTPUTS / "mcg"
USER_AGENT = "people-analytics-automation/1.0 (research; aggregate use only)"
REQUIRED = ["department", "division", "gender", "base_salary", "grade"]
ATTRIBUTION = (
    "Source: Montgomery County, Maryland, open data portal (https://data.montgomerycountymd.gov), "
    "Employee Salaries datasets; analysed and aggregated by this project."
)
GRADE_CONTROLS = [("C(department)", "department")]


class MCGError(RuntimeError):
    """The source could not be read or broke its schema contract."""


def _get(url: str) -> bytes:
    if not url.startswith("https://"):
        raise MCGError(f"only https downloads are allowed: {url}")
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    for attempt in range(1, 5):
        try:
            with urllib.request.urlopen(req, timeout=120) as resp:  # nosec B310 # https only, checked above
                return bytes(resp.read())
        except OSError as exc:
            if attempt == 4:
                raise MCGError(f"{url}: {exc}") from exc
            time.sleep(2**attempt)
    raise MCGError(url)  # pragma: no cover


def discover() -> dict[int, str]:
    """Year -> dataset id for every 'Employee Salaries - YYYY' dataset on the portal."""
    payload = json.loads(_get(f"{PORTAL}/api/catalog/v1?q=employee%20salaries&limit=100"))
    out = {}
    for r in payload["results"]:
        m = re.fullmatch(r"Employee Salaries - (\d{4})", r["resource"]["name"].strip())
        if m:
            out[int(m.group(1))] = r["resource"]["id"]
    if not out:
        raise MCGError("no 'Employee Salaries - YYYY' datasets found on the portal")
    return dict(sorted(out.items()))


def fetch(base: Path = MCG_RAW) -> list[int]:
    """Download each year once (small CSVs, cached in data/raw/mcg, which is gitignored)."""
    base.mkdir(parents=True, exist_ok=True)
    years = discover()
    for year, ds in years.items():
        dest = base / f"salaries_{year}.csv"
        if dest.exists():
            continue
        cols = ",".join(REQUIRED)
        data = _get(f"{PORTAL}/resource/{ds}.csv?$select={cols}&$limit=200000")
        tmp = dest.with_suffix(".part")
        tmp.write_bytes(data)
        tmp.replace(dest)
        log.info("Montgomery County %s: %s bytes", year, len(data))
        time.sleep(1.0)
    return list(years)


def load(path: Path) -> tuple[pd.DataFrame, dict[str, Any]]:
    """Read one year, apply the schema contract, and return the analysable rows plus a quality record."""
    df = pd.read_csv(path, dtype=str)
    missing = [c for c in REQUIRED if c not in df.columns]
    if missing:
        raise MCGError(f"{path.name}: missing required columns {missing}")
    df["base_salary"] = pd.to_numeric(df["base_salary"], errors="coerce")
    bad_salary = df["base_salary"].isna() | (df["base_salary"] <= 0)
    bad_gender = ~df["gender"].isin(["F", "M"])
    no_grade = df["grade"].isna() | (df["grade"].str.strip() == "")
    keep = ~(bad_salary | bad_gender | no_grade)
    quality = {
        "rows": int(len(df)),
        "analysed": int(keep.sum()),
        "salary_missing_or_not_positive": int(bad_salary.sum()),
        "gender_not_f_or_m": int(bad_gender.sum()),
        "no_grade": int(no_grade.sum()),
    }
    d = df[keep].copy()
    d["female"] = (d["gender"] == "F").astype(int)
    d["log_pay"] = np.log(d["base_salary"])
    d["grade"] = d["grade"].str.strip()
    return d, quality


def _status(gap: float) -> str:
    if gap >= FLAG:
        return "flag"  # women paid at least 5% less
    if gap <= -FLAG:
        return "flag_reverse"  # women paid at least 5% more
    return "ok"


def by_grade(d: pd.DataFrame) -> pd.DataFrame:
    rows = []
    for grade, g in d.groupby("grade"):
        n_f, n_m = int(g["female"].sum()), int((1 - g["female"]).sum())
        base = {"grade": grade, "n_female": n_f, "n_male": n_m}
        if min(n_f, n_m) < MIN_CELL:
            rows.append({**base, "n_female": None, "n_male": None, "status": "suppressed"})
            continue
        est = gap_estimate(g, GRADE_CONTROLS, "base_salary")
        rows.append(
            {
                **base,
                "status": _status(est["adjusted_gap"]),
                # the 5% flag uses the point estimate; small grades give wide intervals, so say whether
                # the interval excludes zero before anyone reads a flag as a finding
                "evidence": "ci_excludes_zero"
                if est["adjusted_ci_low"] > 0 or est["adjusted_ci_high"] < 0
                else "ci_includes_zero",
                "raw_gap_pct": round(100 * est["raw_gap"], 2),
                "adjusted_gap_pct": round(100 * est["adjusted_gap"], 2),
                "adjusted_ci_low_pct": round(100 * est["adjusted_ci_low"], 2),
                "adjusted_ci_high_pct": round(100 * est["adjusted_ci_high"], 2),
                "p_value": round(est["p_value"], 4),
                "se_type": est["se_type"],
                "dropped_singletons": est["dropped_singletons"],
            }
        )
    return pd.DataFrame(rows).astype({"n_female": "Int64", "n_male": "Int64"})


def pooled(d: pd.DataFrame, controls: str = "C(grade) + C(department)") -> dict[str, float]:
    """One organisation-wide adjusted gap: log pay on female with grade and department fixed effects."""
    sizes = d.groupby(["grade", "department"])["female"].transform("size")
    fit = smf.ols(f"log_pay ~ female + {controls}", data=d[sizes >= 2]).fit(cov_type="HC1")
    b, (lo, hi) = fit.params["female"], fit.conf_int().loc["female"]
    raw = 1 - d.loc[d.female == 1, "base_salary"].mean() / d.loc[d.female == 0, "base_salary"].mean()
    return {
        "raw_gap_pct": round(100 * float(raw), 2),
        "adjusted_gap_pct": round(100 * float(1 - np.exp(b)), 2),
        "adjusted_ci_low_pct": round(100 * float(1 - np.exp(hi)), 2),
        "adjusted_ci_high_pct": round(100 * float(1 - np.exp(lo)), 2),
    }


def run(download: bool = True, base: Path = MCG_RAW, out: Path = MCG_OUT) -> dict[str, Any]:
    if download:
        fetch(base)
    files = sorted(base.glob("salaries_*.csv"))
    if not files:
        raise MCGError(f"no cached salary files in {base}; run without --skip-download first")
    trend, quality = {}, {}
    for f in files:
        year = int(f.stem.split("_")[1])
        d, q = load(f)
        quality[year] = blank_small(q)
        if is_small(q["rows"] - q["analysed"]):
            quality[year]["rows"] = None  # the difference would show how few rows were left out
        trend[year] = {"employees": int(len(d)), "women": int(d["female"].sum()), **pooled(d)}
    latest_year = max(trend)
    d, _ = load(base / f"salaries_{latest_year}.csv")
    grades = by_grade(d)
    if "dropped_singletons" in grades:
        grades["dropped_singletons"] = grades["dropped_singletons"].mask(grades["dropped_singletons"].between(1, MIN_CELL - 1))
    reported = grades[grades["status"] != "suppressed"]
    # sensitivity 1: division (finer than department) as the organisational control
    by_division = pooled(d, "C(grade) + C(division)")
    # sensitivity 2: drop pay under half the grade median (possible part-time; the data has no FTE field)
    low = d["base_salary"] < 0.5 * d.groupby("grade")["base_salary"].transform("median")
    without_low = pooled(d[~low])
    summary = {
        "source": ATTRIBUTION,
        "latest_year": latest_year,
        "years": sorted(trend),
        "data_quality": quality,
        "method": "within-grade OLS of log base salary on female + department; HC3 (HC1 fallback); 5% flag",
        "grades": int(len(grades)),
        "grades_reported": int(len(reported)),
        "grades_suppressed": int((grades["status"] == "suppressed").sum()),
        "employees_in_reported_grades": int(reported[["n_female", "n_male"]].sum().sum()),
        "flagged_women_paid_less": reported.loc[reported["status"] == "flag", "grade"].tolist(),
        "flagged_women_paid_more": reported.loc[reported["status"] == "flag_reverse", "grade"].tolist(),
        "grades_ci_excludes_zero": int((reported["evidence"] == "ci_excludes_zero").sum()),
        "expected_by_chance_at_95pct": round(0.05 * len(reported), 1),
        "flags_with_ci_excluding_zero": reported.loc[
            reported["status"].str.startswith("flag") & (reported["evidence"] == "ci_excludes_zero"), "grade"
        ].tolist(),
        "pooled_by_year": trend,
        "sensitivity": {
            "division_instead_of_department": by_division,
            "excluding_pay_under_half_grade_median": {**without_low, "rows_excluded": blank_small(int(low.sum()))},
        },
    }
    with staged(out) as (new,):
        grades.to_parquet(new / "mcg_pay_equity_grades.parquet", index=False)
        (new / "mcg_pay_equity.json").write_text(json.dumps(summary, indent=2, default=str))
    return summary
