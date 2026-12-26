"""Shared helpers: dataset assembly from the warehouse and a cluster bootstrap."""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path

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


def cluster_bootstrap(
    groups: np.ndarray, stat: Callable[[np.ndarray], float], n: int = 300, seed: int = 0
) -> tuple[float, float]:
    """95% percentile interval, resampling whole clusters (employees) with replacement."""
    rng = np.random.default_rng(seed)
    inverse, codes = pd.factorize(groups)  # in order of appearance: sorting pseudonyms would depend on the secret key
    members = np.split(np.argsort(inverse, kind="stable"), np.cumsum(np.bincount(inverse))[:-1])
    vals = []
    for _ in range(n):
        pick = rng.integers(0, len(codes), len(codes))
        idx = np.concatenate([members[i] for i in pick])
        vals.append(stat(idx))
    lo, hi = np.percentile(vals, [2.5, 97.5])
    return float(lo), float(hi)
