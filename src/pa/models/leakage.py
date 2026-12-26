"""Single-feature leakage screen.

A synthetic generator can write the answer into one column; a real HRIS can too (a termination
reason that is filled in early, a 'notice period' flag). If any single feature on its own separates
the classes with Gini above the threshold, the build stops until someone justifies it.
"""

from __future__ import annotations

import pandas as pd
from sklearn.metrics import roc_auc_score

from pa.config import SETTINGS

GINI_LIMIT: float = SETTINGS["leakage"]["gini_limit"]


class LeakageError(RuntimeError):
    """A feature is too predictive on its own to be trusted without review."""


def single_feature_gini(X: pd.DataFrame, y: pd.Series) -> dict[str, float]:
    out = {}
    for col in X.columns:
        s = X[col]
        if isinstance(s.dtype, pd.CategoricalDtype) or s.dtype == object:
            score = s.astype(str).map(y.groupby(s.astype(str)).mean())
        else:
            score = pd.to_numeric(s, errors="coerce").astype(float)
            score = score.fillna(score.median())
        auc = roc_auc_score(y, score) if score.nunique() > 1 else 0.5
        out[col] = round(abs(2 * auc - 1), 4)
    return out


def screen(X: pd.DataFrame, y: pd.Series, limit: float = GINI_LIMIT) -> dict[str, float]:
    gini = single_feature_gini(X, y)
    leaky = {k: v for k, v in gini.items() if v > limit}
    if leaky:
        raise LeakageError(f"single-feature Gini above {limit}: {leaky}")
    return gini
