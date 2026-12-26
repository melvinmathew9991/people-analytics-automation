"""Real-data vacancy and separations check: Fulton County, Georgia (USA).

Source: the county's open-data portal (https://sharefulton.fultoncountyga.gov), licence CC BY 4.0. Three datasets: every
established position each week, filled or vacant; every separation with its reason; and the county's own monthly personnel
metrics, used here only to check that this track counts the same way.

What it adds to the other real-data tracks: how long posts stay empty, why people leave, and whether a department's past
says anything about its next six months. Everything is counted per department or for the county. A position usually has one
person in it, so a prediction per position would be a score for a person, and none is made. Salary, hire date and job title
are published by the county but not downloaded.
"""

from __future__ import annotations

import io
import json
import logging
import re
import urllib.parse
from concurrent.futures import ThreadPoolExecutor
from datetime import date
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd
from lifelines import KaplanMeierFitter
from scipy.special import gammaln

from pa.config import MIN_CELL, OUTPUTS, RAW
from pa.mcg import MCGError, _get
from pa.models import forecast
from pa.models.common import cluster_bootstrap
from pa.publish import staged

log = logging.getLogger(__name__)

PORTAL = "https://sharefulton.fultoncountyga.gov"
FULTON_RAW = RAW / "fulton"
FULTON_OUT = OUTPUTS / "fulton"
ATTRIBUTION = (
    "Contains data from Fulton County Government, Georgia (https://sharefulton.fultoncountyga.gov), licensed under "
    "CC BY 4.0; analysed and aggregated by this project."
)
POSITIONS, SEPARATIONS, METRICS = "99kf-rspa", "pvp8-8nav", "bx9e-srw3"
FIRST_YEAR = 2021
POSITION_COLUMNS = ["reportdate", "posnid", "homedeptcd", "objcd", "permtemp", "filledincumbt"]
SEPARATION_COLUMNS = ["separation_dt", "permtemp", "pers_action_desc", "pers_rsn_desc", "dept"]
METRIC_COLUMNS = ["date", "dept", "dept_name", "permtemp", "filled_start", "vacant", "leavers"]
REGULAR = "1000"  # paid from the regular-salaries account: the county leaves time-limited and temporary posts out too

MONTH = pd.DateOffset(months=1)
HALF_YEAR = 6
MIN_SERIES = 100  # a department's headcount is forecast only if it never had fewer filled posts
MAX_BLANK = 0.10  # a weekly report with more blank pay accounts than this is repaired; normal weeks have about 1%
MAX_JUMP = 0.10  # largest believable change in the county's filled posts between two reports
BAND_SIZE = 50  # smallest department given an outlook band
MAX_GAP = 0.01  # largest accepted median difference from the county's own monthly count

RESIGNED, RETIRED, DISMISSED, ENDED, DIED, UNCLEAR = (
    "Resigned",
    "Retired",
    "Dismissed",
    "Appointment or funding ended",
    "Died",
    "Unclear",
)
REASONS = [RESIGNED, RETIRED, DISMISSED, ENDED, DIED, UNCLEAR]
NOT_AN_EXIT = ("GARBAGE", "DECLINED JOB OFFER", "RESCIND JOB OFFER", "FAILED TO REPORT")
BY_DETAIL = (  # the first match wins
    (RETIRED, r"RETIREMENT"),
    (DISMISSED, r"MISCONDUCT|FAILURE TO PERFORM|ABANDONMENT|INSUBORDINATION|ABSENTEEISM|INVOLUNTARY|HARASSMENT"),
    (ENDED, r"COMPLETION OF JOB|APPOINTMENT EXPIRED|TERM EXPIRED|POSITION EXPIRED|LACK OF FUNDS|GRANT FUND|REDUCTION IN FORCE"),
    (RESIGNED, r"RESIGNATION|PERSONAL REASONS|TO ENTER (?:PRIVATE|PUBLIC) SECTOR"),
)


class FultonError(RuntimeError):
    """The source could not be read, broke its schema contract, or no longer matches the county's own figures."""


# -------------------------------------------------------------------- download
def _query(dataset: str, soql: str) -> bytes:
    return _get(f"{PORTAL}/resource/{dataset}.csv?{urllib.parse.urlencode({'$query': soql})}")


def _count(dataset: str, where: str) -> int:
    return int(pd.read_csv(io.BytesIO(_query(dataset, f"select count(*) as n where {where}")))["n"].iloc[0])


def _download(dataset: str, columns: list[str], where: str, dest: Path) -> None:
    """Save the wanted columns. Weekly positions are large, so a cached year with as many rows as the portal is kept."""
    expected = _count(dataset, where)
    if dataset == POSITIONS and dest.exists() and len(pd.read_parquet(dest, columns=columns[:1])) == expected:
        return
    df = pd.read_csv(
        io.BytesIO(_query(dataset, f"select {', '.join(columns)} where {where} order by :id limit 1000000")), dtype=str
    )
    if len(df) != expected:
        raise FultonError(f"{dataset}: got {len(df)} rows, portal reports {expected}")
    tmp = dest.with_suffix(".part")
    df.to_parquet(tmp, index=False)
    tmp.replace(dest)
    log.info("Fulton County %s: %s rows", dest.stem, len(df))


def fetch(base: Path = FULTON_RAW, today: date | None = None) -> None:
    """Weekly positions by year, separations and the county's metrics. Row counts must match."""
    base.mkdir(parents=True, exist_ok=True)
    this_year = (today or date.today()).year
    jobs = [
        (
            POSITIONS,
            POSITION_COLUMNS,
            f"reportdate >= '{y}-01-01' and reportdate < '{y + 1}-01-01'",
            base / f"positions_{y}.parquet",
        )
        for y in range(FIRST_YEAR, this_year + 1)
    ]
    jobs.append((SEPARATIONS, SEPARATION_COLUMNS, f"separation_dt >= '{FIRST_YEAR}-09-01'", base / "separations.parquet"))
    jobs.append((METRICS, METRIC_COLUMNS, "date is not null", base / "metrics.parquet"))
    try:
        with ThreadPoolExecutor(max_workers=3) as pool:
            list(pool.map(lambda j: _download(*j), jobs))
    except MCGError as exc:
        raise FultonError(str(exc)) from exc


def _read(paths: list[Path], columns: list[str]) -> pd.DataFrame:
    if not paths or not all(p.exists() for p in paths):
        raise FultonError("no cached Fulton County files; run without --skip-download first")
    df = pd.concat([pd.read_parquet(p) for p in paths], ignore_index=True)
    missing = [c for c in columns if c not in df.columns]
    if missing:
        raise FultonError(f"{paths[0].name}: missing columns {missing}")
    return df


# -------------------------------------------------------------------- cleaning
def restore_accounts(raw: pd.DataFrame) -> tuple[pd.DataFrame, list[str]]:
    """Fill the pay account in weekly reports where the county left it out, from the same post's nearest good report.

    Seven reports in August and September 2026 have no account for almost every filled post, which would make the county
    look empty. The last good report before is used, or the first one after for a post created in between. A post whose
    account is blank in good reports too stays blank, as in the county's own count.
    """
    blank = raw["objcd"].isna().groupby(raw["reportdate"]).mean()
    broken = sorted(blank.index[blank > MAX_BLANK])
    if not broken:
        return raw, []
    out = raw.copy()
    good = raw[~raw["reportdate"].isin(broken)].drop_duplicates(["reportdate", "posnid"], keep="last").sort_values("reportdate")
    for week in broken:
        rows = out["reportdate"] == week
        before = good[good["reportdate"] < week].drop_duplicates("posnid", keep="last").set_index("posnid")["objcd"]
        after = good[good["reportdate"] > week].drop_duplicates("posnid").set_index("posnid")["objcd"]
        known = pd.concat([before, after[~after.index.isin(before.index)]])
        out.loc[rows, "objcd"] = out.loc[rows, "objcd"].fillna(out.loc[rows, "posnid"].map(known))
    return out, [w[:10] for w in broken]


def regular_positions(raw: pd.DataFrame) -> pd.DataFrame:
    """One row per regular post and week: department and how many people are in it.

    The permanent/temporary column is empty before March 2023, so the pay account decides; posts marked temporary are dropped.
    """
    keep = raw[(raw["objcd"] == REGULAR) & (raw["permtemp"] != "TEMP")]
    df = pd.DataFrame(
        {
            "date": pd.to_datetime(keep["reportdate"].str[:10], format="%Y-%m-%d"),
            "position": keep["posnid"],
            "dept": keep["homedeptcd"],
            "people": pd.to_numeric(keep["filledincumbt"], errors="coerce"),
        }
    )
    if df.isna().any(axis=None):
        raise FultonError(f"positions: empty or unreadable values {df.isna().sum().to_dict()}")
    jump = (df["people"] > 0).groupby(df["date"]).sum().pct_change().abs()
    if (jump > MAX_JUMP).any():
        raise FultonError(f"positions: filled posts change by {jump.max():.0%} in the report of {jump.idxmax():%Y-%m-%d}")
    return df


def reason(action: str, detail: str) -> str:
    """One of six plain reasons from the county's action and reason texts, which overlap and changed over time."""
    if action in NOT_AN_EXIT:
        return UNCLEAR
    if "DECEASED" in action or "DEATH" in action:
        return DIED
    if action.startswith("DISMISSED"):
        return DISMISSED
    text = f"{action} | {detail}"
    return next((name for name, pattern in BY_DETAIL if re.search(pattern, text)), UNCLEAR)


def exits(raw: pd.DataFrame) -> pd.DataFrame:
    """Separations of permanent staff, one row each, with a plain reason."""
    df = raw[raw["permtemp"] == "P"]
    return pd.DataFrame(
        {
            "month": pd.to_datetime(df["separation_dt"].str[:7], format="%Y-%m"),
            "dept": df["dept"],
            "reason": [
                reason(a, r) for a, r in zip(df["pers_action_desc"].fillna(""), df["pers_rsn_desc"].fillna(""), strict=True)
            ],
        }
    ).reset_index(drop=True)


# -------------------------------------------------------------------- monthly counts
def monthly(pos: pd.DataFrame) -> pd.DataFrame:
    """Filled and vacant posts per department in the first weekly report of each month, counted as the county does.

    A post shared by several people counts as neither, about 12 of 4,800: that is the county's rule.
    """
    first = pos.groupby(pos["date"].dt.to_period("M"))["date"].transform("min")
    p = pos[pos["date"] == first]
    p = p.assign(month=p["date"].dt.to_period("M").dt.to_timestamp(), filled=p["people"] == 1, vacant=p["people"] == 0)
    return p.groupby(["month", "dept"], as_index=False)[["filled", "vacant"]].sum()


def reconcile(counts: pd.DataFrame, ex: pd.DataFrame, metrics: pd.DataFrame) -> dict[str, Any]:
    """This track's county totals against the county's own, month by month. ``run`` stops if they drift apart."""
    m = metrics[(metrics["permtemp"] == "Permanent") & (metrics["dept_name"] == "County Overall")]
    county = m.set_index(pd.to_datetime(m["date"].str[:10]))[["filled_start", "vacant", "leavers"]].astype(float)
    county.columns = pd.Index(["county_filled", "county_vacant", "county_exits"])
    posts = county[county["county_filled"] > 0].join(counts.groupby("month")[["filled", "vacant"]].sum(), how="inner")
    left = county.join(ex.groupby("month").size().rename("exits")).fillna({"exits": 0})
    if posts.empty:
        raise FultonError("no month to compare with the county's own figures")
    out: dict[str, Any] = {}
    for name, table in (("filled", posts), ("vacant", posts), ("exits", left)):
        diff = (table[name] - table[f"county_{name}"]).abs()
        out[f"{name}_months"] = int(len(table))
        out[f"{name}_months_exact"] = int((diff == 0).sum())
        out[f"{name}_median_gap"] = round(float((diff / table[f"county_{name}"].clip(lower=1)).median()), 4)
        out[f"{name}_largest_gap"] = round(float((diff / table[f"county_{name}"].clip(lower=1)).max()), 4)
    return out


# -------------------------------------------------------------------- vacancies
def vacancies(pos: pd.DataFrame) -> pd.DataFrame:
    """One row per time a filled post became vacant: days until it was filled again, or until it was last seen vacant.

    Reports are weekly, so a change is dated half-way between the two reports around it. Posts that were already vacant in
    the first report, or created vacant, have no known start and are left out. A post that is abolished while vacant, or
    still vacant now, counts as not refilled so far.
    """
    p = pos.groupby(["position", "date"], as_index=False).agg(people=("people", "max"), dept=("dept", "first"))
    p["vacant"] = p["people"] == 0
    g = p.groupby("position")
    p["before"] = g["date"].shift()
    p["was_vacant"] = g["vacant"].shift()
    turn = p[p["was_vacant"].notna() & (p["vacant"] != p["was_vacant"])].copy()
    turn["at"] = turn["before"] + (turn["date"] - turn["before"]) / 2
    t = turn.groupby("position")
    turn["next"] = t["at"].shift(-1)
    starts = turn[turn["vacant"]].copy()
    starts["last"] = starts["position"].map(g["date"].max())
    starts["refilled"] = starts["next"].notna()
    end = starts["next"].fillna(starts["last"])
    starts["days"] = (end - starts["at"]).dt.total_seconds() / 86_400
    starts["abolished"] = ~starts["refilled"] & (starts["last"] < pos["date"].max())
    return starts[["position", "dept", "at", "days", "refilled", "abolished"]].reset_index(drop=True)


def refill(v: pd.DataFrame, days: tuple[int, ...] = (30, 90, 180, 365)) -> dict[str, Any]:
    """Kaplan-Meier time to refill: median, and the share refilled within some days, with 95% intervals."""
    km = KaplanMeierFitter().fit(v["days"], v["refilled"])
    ci = km.confidence_interval_
    median = float(km.median_survival_time_)
    out: dict[str, Any] = {"vacancies": int(len(v)), "refilled": int(v["refilled"].sum())}
    out["median_days"] = round(median) if np.isfinite(median) else None
    for d in days:
        lo, hi = ci[ci.index <= d].iloc[-1]
        out[f"refilled_{d}d"] = [round(1 - float(x), 3) for x in (km.predict(d), hi, lo)]
    return out


# -------------------------------------------------------------------- department risk
def _blend_weight(y: np.ndarray, mu: np.ndarray) -> float:
    """How many expected exits the county rate is worth, by the likelihood of a gamma-Poisson model on past counts."""

    def loglik(k: float) -> float:
        # each department's true rate is the county rate times a gamma(k, k) factor
        return float((gammaln(y + k) - gammaln(k) + k * np.log(k / (k + mu)) + y * np.log(mu / (k + mu))).sum())

    grid = np.logspace(-1, 3, 81)
    return float(grid[int(np.argmax([loglik(k) for k in grid]))])


def expected(counts: pd.DataFrame, resigned: pd.DataFrame, origin: pd.Timestamp) -> pd.DataFrame:
    """Resignations expected per department in the six months from ``origin``, by three methods that see only earlier months."""
    past = counts[(counts["month"] >= origin - 12 * MONTH) & (counts["month"] < origin)]
    size = past.groupby("dept")["filled"].mean()
    now = counts[counts["month"] == origin].set_index("dept")["filled"]
    seen = resigned[(resigned["month"] >= origin - 12 * MONTH) & (resigned["month"] < origin)].groupby("dept").size()
    d = pd.DataFrame({"filled": now, "size": size}).dropna()
    d = d[(d["filled"] > 0) & (d["size"] > 0)]
    d["past_exits"] = seen.reindex(d.index).fillna(0.0)
    county = d["past_exits"].sum() / d["size"].sum()
    mu = county * d["size"]
    k = _blend_weight(d["past_exits"].to_numpy(), mu.to_numpy())
    half = d["filled"] * HALF_YEAR / 12
    d["county_rate"] = county * half
    d["own_past_rate"] = d["past_exits"] / d["size"] * half
    d["blend"] = county * (d["past_exits"] + k) / (mu + k) * half
    return d


METHODS = ["county_rate", "own_past_rate", "blend"]


def _deviance(y: np.ndarray, mu: np.ndarray) -> np.ndarray:
    mu = np.maximum(mu, 0.1)  # a department without past exits is not expected to have exactly none
    return np.asarray(2 * (np.where(y > 0, y * np.log(np.maximum(y, 1) / mu), 0.0) - (y - mu)))


def department_risk(counts: pd.DataFrame, ex: pd.DataFrame, end: pd.Timestamp) -> tuple[dict[str, Any], pd.DataFrame]:
    """Backtest of the three methods on separate half-years, and the outlook from the best one. ``end``: first month not yet over."""
    resigned = ex[ex["reason"] == RESIGNED]
    first = counts["month"].min() + 13 * MONTH
    origins, o = [], end - HALF_YEAR * MONTH
    months = set(counts["month"])
    while o >= first:
        if o in months:
            origins.append(o)
        o -= HALF_YEAR * MONTH
    rows = []
    for o in sorted(origins):
        d = expected(counts, resigned, o)
        after = resigned[(resigned["month"] >= o) & (resigned["month"] < o + HALF_YEAR * MONTH)].groupby("dept").size()
        rows.append(d.assign(origin=o, actual=after.reindex(d.index).fillna(0.0)).reset_index())
    bt = pd.concat(rows, ignore_index=True)
    y = bt["actual"].to_numpy()
    dev = {m: _deviance(y, bt[m].to_numpy()) for m in METHODS}
    groups = bt["dept"].to_numpy()

    def versus(a: str, b: str) -> list[float]:
        diff = dev[a] - dev[b]
        lo, hi = cluster_bootstrap(groups, lambda i: float(diff[i].mean()), n=1000)
        return [round(float(diff.mean()), 3), round(lo, 3), round(hi, 3)]

    best = min(METHODS, key=lambda m: float(dev[m].mean()))
    big = bt[bt["filled"] >= MIN_CELL]
    result = {
        "outcome": "resignations of permanent staff in the next six months, per department",
        "half_years": [str(o.date()) for o in sorted(origins)],
        "department_periods": int(len(bt)),
        "mean_poisson_deviance": {m: round(float(dev[m].mean()), 3) for m in METHODS},
        "mean_absolute_error": {m: round(float(np.abs(y - bt[m]).mean()), 3) for m in METHODS},
        "rank_correlation": {
            m: round(float((big[m] / big["filled"]).corr(big["actual"] / big["filled"], method="spearman")), 3)
            for m in METHODS
            if m != "county_rate"  # the same rate for everyone ranks no one
        },
        "blend_minus_county_deviance": versus("blend", "county_rate"),
        "blend_minus_own_past_deviance": versus("blend", "own_past_rate"),
        "best_method": best,
        "expected_total": {m: round(float(bt[m].sum())) for m in METHODS},
        "actual_total": int(y.sum()),
    }
    now = expected(counts, resigned, counts["month"].max())
    now["relative_to_county"] = (now[best] / now["filled"]) / (now[best].sum() / now["filled"].sum())
    return result, now


# -------------------------------------------------------------------- forecast
def headcount_forecast(counts: pd.DataFrame, end: pd.Timestamp) -> dict[str, Any]:
    """The simulated track's forecast test, unchanged, on filled posts of the county and its larger departments."""
    wide = counts.pivot(index="month", columns="dept", values="filled")
    months = pd.date_range(wide.index.min(), end, freq="MS")
    absent = [m.strftime("%Y-%m") for m in months.difference(wide.index)]
    total = wide.sum(axis=1)
    big = wide.loc[:, (wide.min() >= MIN_SERIES) & wide.notna().all()]
    full = big.assign(**{forecast.COMPANY: total}).reindex(months).interpolate()  # months without a weekly report
    long = full.rename_axis("month").reset_index().melt("month", var_name="business_unit", value_name="headcount")
    bt = forecast.backtest(long, forecast.CALIBRATION_ORIGIN)
    ev = forecast.scores(bt[bt["origin"] >= forecast.FIRST_ORIGIN])
    table = ev.groupby("model")["mase"].agg(["mean", "median"]).sort_values("mean")
    best = str(table.index[0])
    held = forecast.coverage(bt[bt["model"] == best])
    return {
        "series": int(full.shape[1]),
        "origins": int(ev["origin"].nunique()),
        "horizon_months": forecast.HORIZON,
        "months_filled_in": absent,
        "mean_mase": table["mean"].round(3).to_dict(),
        "median_mase": table["median"].round(3).to_dict(),
        "best_model": best,
        "interval_level": forecast.LEVEL,
        "interval_coverage": round(float(held["inside"].mean()), 3),
    }


# -------------------------------------------------------------------- tables
def hide_small(counts: pd.Series) -> pd.Series:
    """Blank counts of 1 to 9 people, then the smallest others until the blanks add up to at least ten.

    The total is public, so the blanks' sum can always be worked out. Zeros stay: hiding one would add nothing to the sum.
    """
    small = counts.between(1, MIN_CELL - 1)
    hidden = small.copy()
    while hidden.any() and counts[hidden].sum() < MIN_CELL and (counts[~hidden] > 0).any():
        shown = counts[~hidden & (counts > 0)]
        hidden[shown.index[shown == shown.min()]] = True
    return counts.astype("float64").mask(hidden)


def reasons_by_year(ex: pd.DataFrame, counts: pd.DataFrame, end: pd.Timestamp) -> pd.DataFrame:
    """Exits per reason and calendar year. The last year holds only the months that are over."""
    e = ex[(ex["month"] < end) & (ex["month"] >= "2022-01-01")]
    t = (
        e.groupby([e["month"].dt.year.rename("year"), "reason"])
        .size()
        .unstack(fill_value=0)
        .reindex(columns=REASONS, fill_value=0)
    )
    long = t.stack().rename("exits").reset_index()
    base = counts[counts["month"] < end].groupby(["month"])["filled"].sum()
    size = base.groupby(base.index.year).mean()
    months = e.groupby(e["month"].dt.year)["month"].nunique()
    long["months"] = long["year"].map(months)
    long["exits"] = long.groupby("year")["exits"].transform(hide_small)
    long["annual_rate"] = long["exits"] / long["year"].map(size) * 12 / long["months"]
    return long


def departments(
    counts: pd.DataFrame, ex: pd.DataFrame, v: pd.DataFrame, outlook: pd.DataFrame, names: dict[str, str], end: pd.Timestamp
) -> pd.DataFrame:
    """One row per department with at least ten filled posts: vacancy, exits in the last 12 full months, refill time, outlook.

    The outlook is a band, not a number: it comes from past resignations, and a number could be turned back into that count.
    """
    year = ex[(ex["month"] >= end - 12 * MONTH) & (ex["month"] < end)]
    now = counts[counts["month"] == counts["month"].max()].set_index("dept")[["filled", "vacant"]].astype("float64")
    d = now.assign(exits_12m=year.groupby("dept").size()).fillna({"exits_12m": 0.0})
    d["exits_12m"] = hide_small(d["exits_12m"])
    size = counts[(counts["month"] >= end - 12 * MONTH) & (counts["month"] < end)].groupby("dept")["filled"].mean()
    d["turnover_12m"] = d["exits_12m"] / size
    d["vacancy_rate"] = d["vacant"] / (d["filled"] + d["vacant"])
    times = {k: refill(g)["median_days"] for k, g in v.groupby("dept") if g["refilled"].sum() >= MIN_CELL}
    d["median_days_to_refill"] = pd.Series(times, dtype="float64")
    relative = outlook["relative_to_county"].reindex(d.index)
    band = pd.cut(relative, [0, 0.8, 1.2, np.inf], labels=["Lower", "About the same", "Higher"]).astype("object")
    d["resignation_outlook"] = band.where(d["filled"] >= BAND_SIZE, None)
    d = d[d["filled"] >= MIN_CELL]
    d.insert(0, "department", [names.get(str(k), str(k)) for k in d.index])
    return d.sort_values("filled", ascending=False).reset_index(drop=True)


def run(download: bool = True, base: Path = FULTON_RAW, out: Path = FULTON_OUT) -> dict[str, Any]:
    if download:
        fetch(base)
    raw, repaired = restore_accounts(_read(sorted(base.glob("positions_*.parquet")), POSITION_COLUMNS))
    pos = regular_positions(raw)
    raw_exits = _read([base / "separations.parquet"], SEPARATION_COLUMNS)
    metrics = _read([base / "metrics.parquet"], METRIC_COLUMNS)
    ex, counts = exits(raw_exits), monthly(pos)
    end = pos["date"].max().to_period("M").to_timestamp()  # this month is not over: exits are counted up to the one before
    check = reconcile(counts, ex, metrics)
    if check["filled_median_gap"] > MAX_GAP or check["exits_median_gap"] > MAX_GAP or check["vacant_median_gap"] > MAX_GAP:
        raise FultonError(f"counts no longer match the county's own metrics: {check}; nothing published")
    v = vacancies(pos)
    risk, outlook = department_risk(counts, ex, end)
    named = metrics.dropna(subset=["dept", "dept_name"]).drop_duplicates("dept", keep="last")
    names = {k: n.title().replace("'S", "'s") for k, n in zip(named["dept"], named["dept_name"], strict=True)}
    by_year = reasons_by_year(ex, counts, end)
    depts = departments(counts, ex, v, outlook, names, end)
    months = counts.groupby("month")[["filled", "vacant"]].sum().reset_index()
    months["vacancy_rate"] = months["vacant"] / (months["filled"] + months["vacant"])
    last = ex[(ex["month"] >= end - 12 * MONTH) & (ex["month"] < end)]
    size = float(months[(months["month"] >= end - 12 * MONTH) & (months["month"] < end)]["filled"].mean())
    summary: dict[str, Any] = {
        "source": ATTRIBUTION,
        "first_report": str(pos["date"].min().date()),
        "last_report": str(pos["date"].max().date()),
        "weekly_reports": int(pos["date"].nunique()),
        "longest_gap_days": int(pd.Series(sorted(pos["date"].unique())).diff().dt.days.max()),
        "reports_repaired": repaired,
        "reconciliation": check,
        "latest": {
            "filled": int(months["filled"].iloc[-1]),
            "vacant": int(months["vacant"].iloc[-1]),
            "vacancy_rate": round(float(months["vacancy_rate"].iloc[-1]), 4),
        },
        "last_12_months": {
            "to": str((end - pd.Timedelta(days=1)).date()),
            "turnover": round(len(last) / size, 4),
            "resignation_rate": round(float((last["reason"] == RESIGNED).sum()) / size, 4),
        },
        "refill": {**refill(v), "abolished_while_vacant": int(v["abolished"].sum())},
        "refill_by_start_year": {
            str(y): refill(g, (90, 180)) for y, g in v.groupby(v["at"].dt.year) if g["refilled"].sum() >= MIN_CELL
        },
        "department_risk": risk,
        "forecast": headcount_forecast(counts, end),
    }
    with staged(out) as (new,):
        months.to_parquet(new / "fulton_months.parquet", index=False)
        by_year.to_parquet(new / "fulton_exits_by_reason.parquet", index=False)
        depts.to_parquet(new / "fulton_departments.parquet", index=False)
        (new / "fulton_summary.json").write_text(json.dumps(summary, indent=2))
    return summary
