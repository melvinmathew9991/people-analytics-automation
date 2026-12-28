"""Shared helpers: dataset assembly from the warehouse and a cluster bootstrap."""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path
from typing import Any

import duckdb
import numpy as np
import pandas as pd

from pa.config import RESTRICTED, WAREHOUSE

NUMERIC = [
    "compa_ratio",
    "tenure_months",
    "months_since_promo",
    "manager_changed_6m",
    "engagement_score",
    "engagement_age_months",
    "rating",
    "training_12m",
    "job_level",
    "month_of_year",
]
CATEGORICAL = ["job_family", "country", "business_unit", "org_unit", "hire_source"]
FEATURES = NUMERIC + CATEGORICAL
RESAMPLES = 300  # of every bootstrap interval, unless a caller asks for more
PROTECTED_COLUMNS = {"gender", "birth_year", "nationality", "age_band", "female"}


def snapshot_frame(db: Path = WAREHOUSE, horizon_months: int = 6) -> pd.DataFrame:
    """Active-at-month-end snapshots with a 'voluntary exit within the next N months' label.

    ``label_observed`` is False where the label window runs past the end of the data.
    """
    con = duckdb.connect(str(db), read_only=True)
    try:
        df = con.execute(f"""
            WITH months AS (SELECT month, row_number() OVER (ORDER BY month) - 1 AS month_idx FROM dim_date),
                 last AS (SELECT max(month_end) AS end_date FROM dim_date)
            SELECT f.*, m.month_idx, month(f.month) AS month_of_year,
                   CAST(w.termination_type = 'Voluntary'
                        AND w.termination_date >  last_day(f.month)
                        AND w.termination_date <= last_day(f.month) + INTERVAL {horizon_months} MONTH AS INTEGER) AS label,
                   last_day(f.month) + INTERVAL {horizon_months} MONTH <= last.end_date AS label_observed
            FROM fct_employee_month f
            JOIN months m USING (month)
            JOIN stg_workers w USING (pid)
            CROSS JOIN last
            WHERE f.active_end
            ORDER BY f.person_no, f.month  -- fixed order, whatever the key: sampling and model fits must be reproducible
        """).df()  # nosec B608 # a whole number from the code
    finally:
        con.close()
    df["label"] = df["label"].fillna(0).astype(int)
    df["manager_changed_6m"] = df["manager_changed_6m"].astype(int)
    for c in CATEGORICAL:
        df[c] = df[c].astype("category")
    return df


def protected(restricted: Path = RESTRICTED) -> pd.DataFrame:
    """Protected attributes. Only pay_equity and fairness may call this."""
    return pd.read_parquet(restricted / "protected.parquet")


def age_band(birth_year: pd.Series, at_year: pd.Series) -> pd.Series:
    age = at_year - birth_year
    return pd.cut(age, [0, 29, 44, 200], labels=["<30", "30-44", "45+"]).astype(str)


def bootstrap(
    groups: np.ndarray | None, rows: int, stat: Callable[[np.ndarray], Any], n: int = RESAMPLES, seed: int = 0
) -> np.ndarray:
    """What ``stat`` returns, once per resample. It gets the number of times each row was drawn.

    Whole ``groups`` (employees, say) are drawn with replacement, or single rows if there are none. Counts instead of copied rows
    let a statistic sort its data once and not once per resample.
    """
    rng = np.random.default_rng(seed)
    # in order of appearance: sorting pseudonyms would depend on the secret key
    codes = None if groups is None else pd.factorize(groups)[0]
    k = rows if codes is None else int(codes.max()) + 1
    draws = []
    for _ in range(n):
        times = np.bincount(rng.integers(0, k, k), minlength=k)
        draws.append(stat(times if codes is None else times[codes]))
    return np.array(draws)


def interval(draws: np.ndarray) -> tuple[float, float]:
    """95% percentile interval."""
    lo, hi = np.percentile(draws, [2.5, 97.5])
    return float(lo), float(hi)


def cluster_bootstrap(
    groups: np.ndarray, stat: Callable[[np.ndarray], float], n: int = RESAMPLES, seed: int = 0
) -> tuple[float, float]:
    """95% interval of a statistic that takes row numbers, resampling whole clusters (employees) with replacement."""
    rows = np.arange(len(groups))
    return interval(bootstrap(groups, len(rows), lambda times: stat(np.repeat(rows, times)), n, seed))


def pr_auc(y: np.ndarray, p: np.ndarray) -> Callable[[np.ndarray], float]:
    """PR-AUC as a function of how often each row counts: scikit-learn's average precision, with the sorting done once."""
    order = np.argsort(-p, kind="stable")
    hit, score = y[order], p[order]
    last = np.append(score[1:] != score[:-1], True)  # equal scores are one step of the curve

    def stat(times: np.ndarray) -> float:
        t = times[order]
        found, flagged = np.cumsum(t * hit)[last], np.cumsum(t)[last]
        return float((np.diff(found, prepend=0) * found / np.maximum(flagged, 1)).sum() / max(found[-1], 1))

    return stat


def pr_auc_ci(groups: np.ndarray, y: np.ndarray, p: np.ndarray, other: np.ndarray | None = None) -> tuple[float, float]:
    """95% interval of the PR-AUC of ``p``, or of its gain over ``other`` on the same resamples."""
    mine = pr_auc(y, p)
    if other is None:
        return interval(bootstrap(groups, len(y), mine))
    theirs = pr_auc(y, other)
    return interval(bootstrap(groups, len(y), lambda times: mine(times) - theirs(times)))
