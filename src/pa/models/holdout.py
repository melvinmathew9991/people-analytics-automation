"""Train on one period, test on a later one: the comparison shared by the real-data survey and hiring models.

The rule is the attrition model's: logistic regression, unless LightGBM is better on a validation part of the training
period with a 95% interval above zero. The test period is looked at once, after that choice.
"""

from __future__ import annotations

from collections.abc import Callable, Sequence
from concurrent.futures import ThreadPoolExecutor
from typing import Any

import numpy as np
import pandas as pd
from sklearn.metrics import average_precision_score

from pa.models import leakage
from pa.models.attrition import _calibration, _lgb, _logistic, _metrics
from pa.models.common import PROTECTED_COLUMNS

RULE = "logistic unless LightGBM's PR-AUC gain over it on a validation part of the training period has a 95% CI above zero"
RESAMPLES = 100


def bootstrap(groups: np.ndarray | None, rows: int, stat: Callable[[np.ndarray], np.ndarray], seed: int = 0) -> np.ndarray:
    """Every figure ``stat`` returns, once per resample. Rows are drawn, or whole ``groups`` if given."""
    codes = np.arange(rows) if groups is None else pd.factorize(groups)[0]
    members = None if groups is None else [np.flatnonzero(codes == c) for c in range(codes.max() + 1)]

    def draw(k: int) -> np.ndarray:
        rng = np.random.default_rng([seed, k])  # its own stream, so the order in which threads finish does not matter
        if members is None:
            return stat(rng.integers(0, rows, rows))
        return stat(np.concatenate([members[c] for c in rng.integers(0, len(members), len(members))]))

    with ThreadPoolExecutor(max_workers=4) as pool:
        return np.array(list(pool.map(draw, range(RESAMPLES))))


def interval(draws: np.ndarray) -> list[float]:
    """95% percentile interval."""
    return [round(float(v), 4) for v in np.percentile(draws, [2.5, 97.5])]


def evaluate(
    fit: pd.DataFrame,
    validation: pd.DataFrame,
    test: pd.DataFrame,
    numeric: Sequence[str],
    categorical: Sequence[str],
    simple: list[str],
    group: str | None = None,
    reviewed: dict[str, float] | None = None,
    seed: int = 42,
) -> tuple[dict[str, Any], np.ndarray]:
    """Metrics on ``test`` and the chosen model's predictions. Frames need the features and a 0/1 ``label``.

    ``simple`` is the plain baseline to beat. ``group`` names rows that are alike and must be drawn together.
    ``reviewed`` raises the leakage limit for single features whose strength was looked into and has a known, harmless cause.
    """
    features = [*numeric, *categorical]
    if PROTECTED_COLUMNS & set(features):
        raise AssertionError("protected attributes must never be model features")
    train = pd.concat([fit, validation], ignore_index=True)
    reviewed = reviewed or {}
    gini = leakage.screen(train[[f for f in features if f not in reviewed]], train["label"])
    for f, limit in reviewed.items():
        gini |= leakage.screen(train[[f]], train["label"], limit)

    def boosted(on: pd.DataFrame, to: pd.DataFrame) -> np.ndarray:
        model = _lgb(on[features], on["label"], seed, categorical)
        return np.asarray(model.predict_proba(to[features]))[:, 1]

    def logistic(on: pd.DataFrame, to: pd.DataFrame, cols: list[str]) -> np.ndarray:
        model = _logistic(cols, numeric=numeric, categorical=categorical).fit(on[cols], on["label"])
        return np.asarray(model.predict_proba(to[cols]))[:, 1]

    def resampled(frame: pd.DataFrame, preds: list[np.ndarray]) -> np.ndarray:
        """PR-AUC of each prediction in each resample of ``frame``."""
        y = frame["label"].to_numpy()
        groups = frame[group].to_numpy() if group else None
        return bootstrap(groups, len(y), lambda i: np.array([average_precision_score(y[i], p[i]) for p in preds]))

    held = resampled(validation, [boosted(fit, validation), logistic(fit, validation, features)])
    gain = interval(held[:, 0] - held[:, 1])
    chosen = "lightgbm" if gain[0] > 0 else "all_features_logistic"  # settled before any test figure exists

    y = test["label"].to_numpy()
    preds = {
        "base_rate": np.full(len(y), float(train["label"].mean())),
        "simple_logistic": logistic(train, test, simple),
        "all_features_logistic": logistic(train, test, features),
        "lightgbm": boosted(train, test),
    }
    named = [k for k in preds if k != "base_rate"]
    draws = dict(zip(named, resampled(test, [preds[k] for k in named]).T, strict=True))
    models = {k: {m: None if v is None else round(v, 4) for m, v in _metrics(y, p).items()} for k, p in preds.items()}
    models["base_rate"] |= {"recall_at_capacity": None, "precision_at_capacity": None}  # equal scores rank no one
    p = preds[chosen]
    return {
        "train_rows": int(len(train)),
        "test_rows": int(len(test)),
        "train_prevalence": round(float(train["label"].mean()), 4),
        "test_prevalence": round(float(y.mean()), 4),
        "features": features,
        "simple_features": simple,
        "models": models,
        "pr_auc_ci": {k: interval(d) for k, d in draws.items()},
        "chosen_model": chosen,
        "selection_rule": RULE,
        "validation_lightgbm_minus_logistic_pr_auc_ci": gain,
        "chosen_minus_simple_pr_auc_ci": interval(draws[chosen] - draws["simple_logistic"]),
        "calibration_ratio": round(float(p.mean() / y.mean()), 3),
        "calibration_by_decile": _calibration(y, p),
        "leakage_gini": gini,
        "leakage_reviewed_limits": reviewed,
    }, p
