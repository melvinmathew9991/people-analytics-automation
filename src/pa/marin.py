"""Real-data attrition check: County of Marin, California (USA) employee records.

Source: the county's open-data portal (https://data.marincounty.gov), "Employee Jobs and Attributes":
one row per regular-hire employee per year-end, with a masked employee number, hire, termination and
promotion dates, termination reason, department, job class, gender, ethnicity and age range. Licence:
Open Database License (ODbL) 1.0. Rows stay in data/raw/marin (gitignored); only aggregates are published.

The method is the synthetic track's (``models.attrition``): same estimators and hyperparameters, a time
split with no overlap between training labels and test labels, and the same model-selection rule, applied to
the last training year. What
differs is forced by the data: yearly snapshots, so the label is a voluntary exit in the next 12 months,
and fewer features (no pay, manager, engagement or rating).

The county publishes two files with different codings and almost no exits recorded for 2021 between
them, so each file is modelled on its own. Termination fields are used for labels only: in the older
file, rows for people still employed already carry their future termination date.
"""

from __future__ import annotations

import io
import json
import logging
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd

from pa.config import MIN_CELL, OUTPUTS, RAW
from pa.mcg import MCGError, _get
from pa.models import leakage
from pa.models.attrition import _calibration, _lgb, _logistic, _metrics
from pa.models.common import PROTECTED_COLUMNS, pr_auc_ci
from pa.models.fairness import gap_ci, group_table, published_gap
from pa.publish import staged
from pa.suppress import blank_small, is_small, small_parts

log = logging.getLogger(__name__)

PORTAL = "https://data.marincounty.gov"
MARIN_RAW = RAW / "marin"
MARIN_OUT = OUTPUTS / "marin"
ATTRIBUTION = (
    "Contains information from 'Employee Jobs and Attributes' (County of Marin, CA, https://data.marincounty.gov), "
    "made available under the Open Database License (ODbL) 1.0; analysed and aggregated by this project."
)
MISSING = "Not recorded"
AGE_BANDS = {
    "18 to 24": "<35",
    "25 to 34": "<35",
    "35 to 44": "35-54",
    "45 to 54": "35-54",
    "55 to 64": "55+",
    "65 or older": "55+",
}
# Leakage-screen exemption, reviewed 2026-12-25. Tenure alone passes the 0.35 Gini limit in 2022-2026 (0.386).
# It is a real effect: exit rates fall steadily with tenure (7.1% in year one, 1.0% after ten), OPM's federal
# data shows the same shape, and using each person's first recorded hire date gives the same Gini (0.385), so
# later edits to hire dates are not leaking the outcome. Every other feature keeps the shared limit.
REVIEWED_GINI_LIMIT = {"tenure_years": 0.50}
PROTECTED = PROTECTED_COLUMNS | {"ethnicity"}


class MarinError(RuntimeError):
    """The source could not be read or broke its schema contract."""


@dataclass(frozen=True)
class Period:
    name: str
    dataset: str
    columns: dict[str, str]  # source column -> project column
    active: str  # value of the active flag for people employed at the snapshot
    numeric: tuple[str, ...]
    categorical: tuple[str, ...]
    test_from: int  # first test snapshot year; every earlier snapshot's label window has closed by then

    @property
    def features(self) -> list[str]:
        return [*self.numeric, *self.categorical]


PERIODS = (
    Period(
        name="2013-2020",
        dataset="jd8p-5ykr",
        columns={
            "open_data_person_number": "pid",
            "date_point": "snapshot",
            "active_on_date": "active",
            "regular_hire_date": "hire_date",
            "termination_date": "termination_date",
            "termination_reason": "termination_reason",
            "department_on_date": "department",
            "soc_job_group_description_on_date": "job_group",
            "eeo4_job_code_on_date": "eeo_class",
            "mgmt_level_soc_code_11_on_date": "management_level",
            "regular_hire_origin": "hire_origin",
            "gender": "gender",
            "ethnic_origin": "ethnicity",
            "age_range_on_date": "age_range",
        },
        active="1",
        numeric=("tenure_years", "hired_before_2013"),
        categorical=("department", "job_group", "eeo_class", "management_level", "hire_origin"),
        test_from=2017,
    ),
    Period(
        name="2022-2026",
        dataset="w7aq-ay3z",
        columns={
            "maskedemployeenumber": "pid",
            "pointintime": "snapshot",
            "activeemployee": "active",
            "regularhiredate": "hire_date",
            "terminationdate": "termination_date",
            "terminationreason": "termination_reason",
            "department": "department",
            "eeoclassdescription": "eeo_class",
            "ismanagement": "is_management",
            "promotiondate": "promotion_date",
            "gender": "gender",
            "ethnicorigin": "ethnicity",
            "agerange": "age_range",
        },
        active="Yes",
        numeric=("tenure_years", "promoted_12m"),
        categorical=("department", "eeo_class", "is_management"),
        test_from=2024,
    ),
)


def fetch(base: Path = MARIN_RAW) -> None:
    """Download each file, again only when the portal says its rows changed. Row counts must match the portal's."""
    base.mkdir(parents=True, exist_ok=True)

    def one(p: Period) -> None:
        dest, stamp = base / f"{p.dataset}.csv", base / f"{p.dataset}.version"
        version = str(json.loads(_get(f"{PORTAL}/api/views/{p.dataset}.json"))["rowsUpdatedAt"])
        if dest.exists() and stamp.exists() and stamp.read_text() == version:
            return
        expected = int(json.loads(_get(f"{PORTAL}/resource/{p.dataset}.json?$select=count(*)"))[0]["count"])
        data = _get(f"{PORTAL}/resource/{p.dataset}.csv?$select={','.join(p.columns)}&$order=:id&$limit=500000")
        rows = len(pd.read_csv(io.BytesIO(data), dtype=str))
        if rows != expected:
            raise MarinError(f"{p.dataset}: got {rows} rows, portal reports {expected}")
        tmp = dest.with_suffix(".part")
        tmp.write_bytes(data)
        tmp.replace(dest)
        stamp.write_text(version)
        log.info("Marin County %s: %s rows", p.name, rows)

    try:
        with ThreadPoolExecutor(max_workers=2) as pool:
            list(pool.map(one, PERIODS))
    except MCGError as exc:
        raise MarinError(str(exc)) from exc


def load(path: Path, period: Period) -> pd.DataFrame:
    df = pd.read_csv(path, dtype=str)
    missing = [c for c in period.columns if c not in df.columns]
    if missing:
        raise MarinError(f"{path.name}: missing required columns {missing}")
    df = df[list(period.columns)].rename(columns=period.columns)
    for c in ("snapshot", "hire_date", "termination_date", "promotion_date"):
        if c in df.columns:
            df[c] = pd.to_datetime(df[c])
    if df[["pid", "snapshot"]].isna().any(axis=None):
        raise MarinError(f"{path.name}: employee number or snapshot date missing on some rows")
    if df.loc[df["active"] == period.active, "hire_date"].isna().any():
        raise MarinError(f"{path.name}: hire date missing for people still employed")
    if df.duplicated(["pid", "snapshot"]).any():
        raise MarinError(f"{path.name}: more than one row for an employee on the same date")
    return df


def exit_type(reason: pd.Series) -> pd.Series:
    """voluntary (resignation), retirement, or other (dismissal, death, end of term, blank)."""
    r = reason.fillna("").str.upper().str.strip()
    retire = r.str.contains("RETIRE")
    return pd.Series(np.select([retire, r.str.startswith("VOL")], ["retirement", "voluntary"], "other"), index=reason.index)


def panel(df: pd.DataFrame, period: Period) -> tuple[pd.DataFrame, dict[str, Any]]:
    """People employed at each year-end with a full 12-month follow-up, their label, and a quality record.

    Raw termination columns are dropped here, so nothing after this point can use them as a feature.
    """
    exits = df.loc[df["termination_date"].notna(), ["pid", "termination_date", "termination_reason"]]
    exits = exits.assign(kind=exit_type(exits["termination_reason"])).drop_duplicates(["pid", "termination_date"])

    active = df["active"] == period.active
    future = active & (df["termination_date"] > df["snapshot"])
    # still flagged active after a recorded exit, with no later hire date: treated as gone
    stale = active & (df["termination_date"] <= df["snapshot"]) & (df["hire_date"] <= df["termination_date"])
    year_end = (df["snapshot"].dt.month == 12) & (df["snapshot"].dt.day == 31)
    snap = df[active & ~stale & year_end].drop(columns=["termination_date", "termination_reason", "active"])
    snap = snap.assign(horizon=snap["snapshot"] + pd.DateOffset(years=1))
    snap = snap[snap["horizon"] <= df["snapshot"].max()]

    hits = snap[["pid", "snapshot", "horizon"]].merge(exits, on="pid")
    hits = hits[(hits["termination_date"] > hits["snapshot"]) & (hits["termination_date"] <= hits["horizon"])]
    first = hits.sort_values("termination_date").drop_duplicates(["pid", "snapshot"])[["pid", "snapshot", "kind"]]
    snap = snap.merge(first, on=["pid", "snapshot"], how="left")
    seen = pd.MultiIndex.from_frame(df[["pid", "snapshot"]])
    present = pd.MultiIndex.from_frame(snap[["pid", "horizon"]]).isin(seen)
    unknown = snap["kind"].isna() & ~present
    quality = {
        "rows": int(len(df)),
        "employees": int(df["pid"].nunique()),
        "active_rows_carrying_a_future_termination_date": int(future.sum()),
        "active_rows_after_a_recorded_exit_excluded": int(stale.sum()),
        "outcome_unknown_excluded": {
            str(k): int(v) for k, v in snap.loc[unknown, "snapshot"].dt.year.value_counts().sort_index().items()
        },
        "inactive_rows_without_hire_date": int(df["hire_date"].isna().sum()),
        "exits_with_blank_reason": int(exits["termination_reason"].isna().sum()),
    }
    snap = snap[~unknown].copy()
    snap["kind"] = snap["kind"].fillna("stayed")
    snap["label"] = (snap["kind"] == "voluntary").astype(int)
    snap["year"] = snap["snapshot"].dt.year
    snap["tenure_years"] = (snap["snapshot"] - snap["hire_date"]).dt.days / 365.25
    if "hired_before_2013" in period.numeric:  # the county masks these hire dates as 2012-12-31
        snap["hired_before_2013"] = (snap["hire_date"] <= "2012-12-31").astype(int)
    if "promoted_12m" in period.numeric:
        since = snap["snapshot"] - snap["promotion_date"]
        snap["promoted_12m"] = ((since >= pd.Timedelta(0)) & (since <= pd.Timedelta(days=366))).astype(int)
    for c in period.categorical:
        snap[c] = snap[c].fillna(MISSING).str.strip().astype("category")
    snap["age_band"] = snap["age_range"].map(AGE_BANDS)
    snap["gender"] = snap["gender"].map({"F": "Female", "M": "Male", "Female": "Female", "Male": "Male"})
    snap["ethnicity"] = snap["ethnicity"].str.strip()
    return snap.sort_values(["pid", "snapshot"]).reset_index(drop=True), quality


def yearly(snap: pd.DataFrame) -> list[dict[str, Any]]:
    """Twelve-month exit rates of the people employed at each year-end."""
    rows = []
    for year, g in snap.groupby("year"):
        row: dict[str, Any] = {"year_end": int(year), "employees": int(len(g))}
        for kind in ("voluntary", "retirement", "other"):
            n = int((g["kind"] == kind).sum())
            row[f"{kind}_rate_pct"] = None if is_small(n) else round(100 * n / len(g), 2)
        rows.append(row)
    return rows


def model(snap: pd.DataFrame, period: Period, seed: int = 42) -> tuple[dict[str, Any], pd.DataFrame]:
    feats = period.features
    if PROTECTED & set(feats):
        raise AssertionError("protected attributes must never be model features")
    train, test = snap[snap["year"] < period.test_from], snap[snap["year"] >= period.test_from].copy()
    if train.empty or test.empty or not train["label"].any() or not test["label"].any():
        raise MarinError(f"{period.name}: no labelled exits on one side of the time split")
    gini = leakage.screen(train[[f for f in feats if f not in REVIEWED_GINI_LIMIT]], train["label"])
    for f, limit in REVIEWED_GINI_LIMIT.items():
        gini |= leakage.screen(train[[f]], train["label"], limit)
    y_tr, y = train["label"].to_numpy(), test["label"].to_numpy()

    def logistic(on: pd.DataFrame, to: pd.DataFrame, cols: list[str]) -> np.ndarray:
        m = _logistic(cols, numeric=period.numeric, categorical=period.categorical)
        return np.asarray(m.fit(on[cols], on["label"].to_numpy()).predict_proba(to[cols]))[:, 1]

    def boosted(on: pd.DataFrame, to: pd.DataFrame) -> np.ndarray:
        return np.asarray(_lgb(on[feats], on["label"], seed, list(period.categorical)).predict_proba(to[feats]))[:, 1]

    # settled before any test figure exists: fitted on the earlier years, compared on the last training year
    last = int(train["year"].max())
    fit, val = train[train["year"] < last], train[train["year"] == last]
    if fit.empty or not fit["label"].any() or not val["label"].any():
        raise MarinError(f"{period.name}: too few training years with exits to choose a model")
    held = pr_auc_ci(val["pid"].to_numpy(), val["label"].to_numpy(), boosted(fit, val), logistic(fit, val, feats))
    chosen = "lightgbm" if held[0] > 0 else "all_features_logistic"
    preds = {
        "base_rate": np.full(len(y), y_tr.mean()),
        "tenure_only_logistic": logistic(train, test, ["tenure_years"]),
        "all_features_logistic": logistic(train, test, feats),
        "lightgbm": boosted(train, test),
    }
    groups = test["pid"].to_numpy()

    def ci(a: str, b: str | None = None) -> list[float]:
        return [round(v, 4) for v in pr_auc_ci(groups, y, preds[a], preds[b] if b else None)]

    test["p"] = preds[chosen]
    return {
        "train_snapshots": sorted(int(v) for v in train["year"].unique()),
        "test_snapshots": sorted(int(v) for v in test["year"].unique()),
        "train_rows": int(len(train)),
        "test_rows": int(len(test)),
        "train_exits": int(y_tr.sum()),
        "test_exits": int(y.sum()),
        "train_prevalence": round(float(y_tr.mean()), 4),
        "test_prevalence": round(float(y.mean()), 4),
        "models": {k: {m: None if v is None else round(v, 4) for m, v in _metrics(y, p).items()} for k, p in preds.items()},
        "pr_auc_ci": {k: ci(k) for k in preds if k != "base_rate"},
        "validation_snapshot": last,
        "validation_lightgbm_minus_logistic_pr_auc_ci": [round(v, 4) for v in held],
        "lightgbm_minus_logistic_pr_auc_ci": ci("lightgbm", "all_features_logistic"),
        "logistic_minus_tenure_pr_auc_ci": ci("all_features_logistic", "tenure_only_logistic"),
        "chosen_model": chosen,
        "calibration_ratio": round(float(test["p"].mean() / y.mean()), 3),
        "calibration_by_decile": _calibration(y, preds[chosen]),
        "leakage_gini": gini,
        "leakage_reviewed_limits": REVIEWED_GINI_LIMIT,
    }, test


def _gap(test: pd.DataFrame, table: pd.DataFrame, group: str, a: str, b: str) -> dict[str, list[float] | None]:
    return {m: published_gap(table, gap_ci(test, group, a, b, m), a, b, m) for m in ("flag_rate", "recall")}


def fairness(test: pd.DataFrame) -> tuple[pd.DataFrame, dict[str, Any]]:
    """Protected attributes are used only here, after scoring."""
    parts = []
    for col in ("gender", "age_band", "ethnicity"):
        t = group_table(test, col)
        people = test.groupby(col)["pid"].nunique()
        exits = test.groupby(col)["label"].sum()
        t = t[t["group"].map(people) >= MIN_CELL].copy()
        # recall and calibration need enough actual exits to mean anything (and to be safe to publish)
        t["enough_exits"] = t["group"].map(exits) >= MIN_CELL
        t.loc[~t["enough_exits"], ["observed_rate", "calibration_ratio", "recall", "precision"]] = np.nan
        parts.append(t)
    gaps = {
        "gender_female_minus_male": _gap(test, parts[0], "gender", "Female", "Male"),
        "age_under35_minus_55plus": _gap(test, parts[1], "age_band", "<35", "55+"),
    }
    return pd.concat(parts, ignore_index=True).round(4), gaps


def by_department(test: pd.DataFrame) -> tuple[pd.DataFrame, float]:
    """Expected against observed exits per department over the test years, small cells suppressed.

    Also returns the rank correlation of expected and observed rates over departments of MIN_CELL+ people.
    """
    t = (
        test.groupby("department", observed=True)
        .agg(
            people=("pid", "nunique"), person_years=("pid", "size"), expected_exits=("p", "sum"), observed_exits=("label", "sum")
        )
        .reset_index()
    )
    big = t[t["people"] >= MIN_CELL]
    rho = (big["expected_exits"] / big["person_years"]).corr(big["observed_exits"] / big["person_years"], method="spearman")
    t["department"] = t["department"].astype(str)
    t["expected_exits"] = t["expected_exits"].round(1).where(t["people"] >= MIN_CELL)
    # the period's total is published, so one hidden department could be worked out from the others
    shown = ~small_parts(t.assign(period=0), "observed_exits", [], ["period"])["observed_exits"] & (
        t["observed_exits"] >= MIN_CELL
    )
    t["observed_exits"] = t["observed_exits"].astype("float64").where(shown)
    t[["people", "person_years"]] = t[["people", "person_years"]].astype("float64").where(t["people"] >= MIN_CELL)
    return t.sort_values("department").reset_index(drop=True), float(rho)


def run(download: bool = True, base: Path = MARIN_RAW, out: Path = MARIN_OUT) -> dict[str, Any]:
    if download:
        fetch(base)
    results: dict[str, Any] = {}
    fair_tables, dept_tables = [], []
    for p in PERIODS:
        path = base / f"{p.dataset}.csv"
        if not path.exists():
            raise MarinError(f"no cached file {path}; run without --skip-download first")
        snap, quality = panel(load(path, p), p)
        metrics, test = model(snap, p)
        table, gaps = fairness(test)
        depts, rho = by_department(test)
        fair_tables.append(table.assign(period=p.name))
        dept_tables.append(depts.assign(period=p.name))
        results[p.name] = {
            "data_quality": blank_small(quality),
            "exit_rates_by_year_end": yearly(snap),
            "attrition": metrics,
            "fairness_gaps": gaps,
            "department_rank_correlation": round(rho, 3),
        }
    summary: dict[str, Any] = {
        "source": ATTRIBUTION,
        "label": "voluntary exit (not retirement) in the 12 months after a year-end snapshot",
        "selection_rule": "logistic unless LightGBM's PR-AUC gain over it on the last training year has a 95% CI above zero",
        "periods": results,
    }
    with staged(out) as (new,):
        pd.concat(fair_tables, ignore_index=True).to_parquet(new / "marin_fairness_groups.parquet", index=False)
        pd.concat(dept_tables, ignore_index=True).to_parquet(new / "marin_departments.parquet", index=False)
        (new / "marin_attrition.json").write_text(json.dumps(summary, indent=2))
    return summary
