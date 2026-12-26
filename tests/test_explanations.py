"""Driver explanations add up to the model's score, for the model shipped today and the one that may replace it."""

from __future__ import annotations

import json

import numpy as np
import pytest

from pa.models import attrition
from pa.models.common import FEATURES, snapshot_frame


@pytest.fixture(scope="module")
def frames(pipeline):
    paths, _ = pipeline
    df = snapshot_frame(paths.warehouse)
    return df, *attrition.split(df)


@pytest.mark.parametrize("kind", ["lightgbm", "all_features_logistic"])
def test_contributions_add_up_to_the_score(frames, kind) -> None:
    _, train, test, _ = frames
    X = test[FEATURES].head(500)
    if kind == "lightgbm":
        model = attrition._lgb(train[FEATURES], train["label"], 42)
        log_odds = model.predict(X, raw_score=True)
    else:
        model = attrition._logistic(FEATURES).fit(train[FEATURES], train["label"])
        log_odds = model.decision_function(X)
    parts = attrition._contributions(model, X, kind)
    assert list(parts.columns) == FEATURES and (parts.index == X.index).all()
    # what is left over is the model's average score: the same number for everyone
    rest = np.asarray(log_odds) - parts.sum(axis=1).to_numpy()
    assert np.ptp(rest) < 1e-6 < np.ptp(log_odds)


def test_pipeline_works_if_lightgbm_is_chosen(frames, monkeypatch, tmp_path) -> None:
    """The rule picks LightGBM when its gain is clearly above zero, which has not happened on real runs so far."""
    df, _, test, latest = frames
    monkeypatch.setattr(attrition, "cluster_bootstrap", lambda *a, **k: (0.01, 0.02))
    res = attrition.train_and_evaluate(df)
    assert res.metrics["chosen_model"] == "lightgbm"
    assert len(res.test) == len(test) and res.test["p"].between(0, 1).all()
    assert set(res.importance["feature"]) == set(FEATURES) and (res.importance["mean_abs_contribution"] >= 0).all()
    risk = res.team_risk
    assert "pid" not in risk.columns and len(risk) == latest["org_unit"].nunique()
    shown = risk[risk["band"] != "suppressed"]
    drivers = {d for row in shown["top_drivers"] for d in row.split(", ") if d}
    assert drivers and drivers <= set(attrition.ACTIONABLE)
    attrition.save(res, tmp_path)
    assert json.loads((tmp_path / "attrition_metrics.json").read_text())["chosen_model"] == "lightgbm"
