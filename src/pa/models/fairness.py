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

from pa.config import MIN_CELL, OUTPUTS
from pa.models.common import FEATURES, age_band, cluster_bootstrap

CAPACITY = 0.10


def group_table(scored: pd.DataFrame, group: str) -> pd.DataFrame:
    thr = np.quantile(scored["p"], 1 - CAPACITY)
    scored = scored.assign(flag=scored["p"] >= thr)
    rows = []
    for g, d in scored.groupby(group):
        if len(d) < MIN_CELL:
            continue
        exits = d["label"].sum()
        rows.append(
            {
                "group_type": group,
                "group": g,
                "n": len(d),
                "observed_rate": d["label"].mean(),
                "mean_predicted": d["p"].mean(),
                "calibration_ratio": d["p"].mean() / max(d["label"].mean(), 1e-9),
                "flag_rate": d["flag"].mean(),
                "recall": d.loc[d["label"] == 1, "flag"].mean() if exits else np.nan,
                "precision": d.loc[d["flag"], "label"].mean() if d["flag"].any() else np.nan,
            }
        )
    return pd.DataFrame(rows)


def gap_ci(scored: pd.DataFrame, group: str, a: str, b: str, metric: str) -> tuple[float, float, float]:
    """Group a minus group b in flag rate or recall, with a 95% employee-cluster bootstrap interval."""
    thr = np.quantile(scored["p"], 1 - CAPACITY)
    flag = (scored["p"] >= thr).to_numpy()
    g = scored[group].to_numpy()
    y = scored["label"].to_numpy()

    def value(idx: np.ndarray) -> float:
        # index with idx itself: an employee drawn twice must count twice, or the interval comes out too narrow
        f, gi = flag[idx], g[idx]
        keep = np.ones(len(idx), dtype=bool) if metric == "flag_rate" else y[idx] == 1

        def m(mask: np.ndarray) -> float:
            return float(f[mask].mean()) if mask.any() else np.nan

        return m(keep & (gi == a)) - m(keep & (gi == b))

    point = value(np.arange(len(g)))
    lo, hi = cluster_bootstrap(scored["pid"].to_numpy(), value, n=300)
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
    table = pd.concat([group_table(d, "gender"), group_table(d, "age_band")], ignore_index=True)
    gaps = {}
    for metric in ("flag_rate", "recall"):
        gaps[f"gender_{metric}_female_minus_male"] = gap_ci(d, "gender", "Female", "Male", metric)
        gaps[f"age_{metric}_under30_minus_45plus"] = gap_ci(d, "age_band", "<30", "45+", metric)
    sample = test_features.assign(pid=test_scored["pid"].to_numpy()).merge(protected[["pid", "gender"]], on="pid")
    sample = sample.sample(min(20_000, len(sample)), random_state=0)
    proxy = proxy_check(sample[FEATURES], (sample["gender"] == "Female").astype(int))
    table.to_parquet(out / "fairness_groups.parquet", index=False)
    result = {
        "capacity": CAPACITY,
        "groups": table.round(4).to_dict("records"),
        "gaps": {k: [round(x, 4) for x in v] for k, v in gaps.items()},
        "gender_proxy_auc": round(proxy, 4),
    }
    (out / "fairness_metrics.json").write_text(json.dumps(result, indent=2))
    return result
