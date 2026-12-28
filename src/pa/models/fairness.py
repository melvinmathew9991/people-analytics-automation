"""Fairness audit of the attrition model across gender and age band.

Protected attributes are joined here, after scoring, and never used as features. The audit asks
whether the model's errors and flags fall unevenly on a group, and whether the features it does use
can reconstruct a protected attribute (a proxy check).
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import roc_auc_score
from sklearn.model_selection import cross_val_predict
from sklearn.pipeline import make_pipeline
from sklearn.preprocessing import OneHotEncoder

from pa.config import MIN_CELL, OUTPUTS, SETTINGS
from pa.models.common import FEATURES, age_band, bootstrap, interval
from pa.suppress import is_small

CAPACITY: float = SETTINGS["attrition"]["capacity"]


def group_table(scored: pd.DataFrame, group: str) -> pd.DataFrame:
    """Flags, errors and calibration per group. Figures that rest on 1 to 9 exits or flags are blank."""
    thr = np.quantile(scored["p"], 1 - CAPACITY)
    scored = scored.assign(flag=scored["p"] >= thr)
    rows = []
    for g, d in scored.groupby(group):
        if len(d) < MIN_CELL:
            continue
        exits, flagged = int(d["label"].sum()), int(d["flag"].sum())
        caught = int(d.loc[d["flag"], "label"].sum())
        few_caught = is_small(caught) or is_small(exits - caught) or is_small(flagged - caught)
        row = {
            "group_type": group,
            "group": g,
            "n": len(d),
            "observed_rate": d["label"].mean(),
            "mean_predicted": d["p"].mean(),
            "calibration_ratio": d["p"].mean() / max(d["label"].mean(), 1e-9),
            "flag_rate": flagged / len(d),
            "recall": caught / exits if exits else np.nan,
            "precision": caught / flagged if flagged else np.nan,
        }
        if is_small(exits):
            row |= dict.fromkeys(["observed_rate", "calibration_ratio", "recall", "precision"], np.nan)
        if is_small(flagged):
            row |= dict.fromkeys(["flag_rate", "precision"], np.nan)
        if few_caught:
            row |= dict.fromkeys(["recall", "precision"], np.nan)
        rows.append(row)
    table = pd.DataFrame(rows)
    # the overall figure is published too, so one blank group could be worked out from the others
    for col in ("observed_rate", "flag_rate", "recall", "precision") if len(table) else ():
        if table[col].isna().sum() == 1 and table[col].notna().any():
            table.loc[table.loc[table[col].notna(), "n"].idxmin(), col] = np.nan
    if len(table):
        table.loc[table["observed_rate"].isna(), "calibration_ratio"] = np.nan
    return table


def published_gap(table: pd.DataFrame, gap: tuple[float, float, float], a: str, b: str, metric: str) -> list[float] | None:
    """The gap between two groups, or None when either group's own figure is hidden: the gap would reveal it."""
    shown = table.set_index("group")[metric].reindex([a, b]).notna().all() if len(table) else False
    return [round(x, 4) for x in gap] if shown else None


def gap_ci(scored: pd.DataFrame, group: str, a: str, b: str, metric: str) -> tuple[float, float, float]:
    """Group a minus group b in flag rate or recall, with a 95% employee-cluster bootstrap interval."""
    thr = np.quantile(scored["p"], 1 - CAPACITY)
    flag = (scored["p"] >= thr).to_numpy()
    g = scored[group].to_numpy()
    y = scored["label"].to_numpy()

    keep = np.ones(len(g), dtype=bool) if metric == "flag_rate" else y == 1
    in_a, in_b = keep & (g == a), keep & (g == b)

    def value(times: np.ndarray) -> float:
        """An employee drawn twice counts twice, or the interval would come out too narrow."""

        def m(mask: np.ndarray) -> float:
            n = times[mask].sum()
            return float(times[mask & flag].sum() / n) if n else np.nan

        return m(in_a) - m(in_b)

    point = value(np.ones(len(g), dtype=int))
    lo, hi = interval(bootstrap(scored["pid"].to_numpy(), len(g), value))
    return point, lo, hi


def proxy_check(features: pd.DataFrame, target: pd.Series) -> float:
    """Cross-validated AUC of predicting a protected attribute from the model's features."""
    X = features.copy()
    for c in X.columns:
        X[c] = X[c].astype(str)
    model = make_pipeline(OneHotEncoder(handle_unknown="ignore", min_frequency=20), LogisticRegression(max_iter=1000))
    p = cross_val_predict(model, X, target, cv=3, method="predict_proba")[:, 1]
    return float(roc_auc_score(target, p))


def run(test_scored: pd.DataFrame, test_features: pd.DataFrame, protected: pd.DataFrame, out: Path = OUTPUTS) -> dict[str, Any]:
    d = test_scored.merge(protected[["pid", "gender", "birth_year"]], on="pid", how="left")
    d["age_band"] = age_band(d["birth_year"], d["month"].dt.year)
    gender, age = group_table(d, "gender"), group_table(d, "age_band")
    table = pd.concat([gender, age], ignore_index=True)
    gaps = {}
    for metric in ("flag_rate", "recall"):
        gap = gap_ci(d, "gender", "Female", "Male", metric)
        gaps[f"gender_{metric}_female_minus_male"] = published_gap(gender, gap, "Female", "Male", metric)
        gap = gap_ci(d, "age_band", "<30", "45+", metric)
        gaps[f"age_{metric}_under30_minus_45plus"] = published_gap(age, gap, "<30", "45+", metric)
    sample = test_features.assign(pid=test_scored["pid"].to_numpy()).merge(protected[["pid", "gender"]], on="pid")
    sample = sample.sample(min(20_000, len(sample)), random_state=0)
    proxy = proxy_check(sample[FEATURES], (sample["gender"] == "Female").astype(int))
    table.to_parquet(out / "fairness_groups.parquet", index=False)
    result = {
        "capacity": CAPACITY,
        "groups": table.round(4).astype(object).where(table.notna(), None).to_dict("records"),
        "gaps": gaps,
        "gender_proxy_auc": round(proxy, 4),
    }
    (out / "fairness_metrics.json").write_text(json.dumps(result, indent=2))
    return result
