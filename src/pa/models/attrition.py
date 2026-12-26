"""Six-month voluntary attrition model.

Trained on quarterly snapshots with a time split and a six-month embargo, so no test label window
overlaps a training window. The model is chosen on the last training snapshots, never on the test period. Individual scores never leave this module: the only persisted output is
team-level expected exits and drivers, suppressed below the minimum cell size.
"""

from __future__ import annotations

import json
import warnings
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import lightgbm as lgb
import numpy as np
import pandas as pd
import shap
from sklearn.compose import ColumnTransformer
from sklearn.impute import SimpleImputer
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import average_precision_score, brier_score_loss, roc_auc_score
from sklearn.pipeline import Pipeline, make_pipeline
from sklearn.preprocessing import OneHotEncoder, StandardScaler

from pa.config import MIN_CELL, OUTPUTS, REFERENCE_MONTHS, SETTINGS
from pa.models import leakage
from pa.models.common import CATEGORICAL, FEATURES, NUMERIC, PROTECTED_COLUMNS, cluster_bootstrap
from pa.suppress import is_small, small_rates

_CFG: dict[str, Any] = SETTINGS["attrition"]
SNAPSHOT_STEP: int = _CFG["snapshot_step"]
EMBARGO: int = _CFG["embargo_months"]
# last training and first test snapshot of the reference window; ``split_points`` moves them for longer ones
TRAIN_LAST_IDX: int = _CFG["train_last_month"]
TEST_FIRST_IDX = TRAIN_LAST_IDX + EMBARGO
VALIDATION_SNAPSHOTS: int = _CFG["validation_snapshots"]
CAPACITY: float = _CFG["capacity"]
HIGH: float = _CFG["band_high"]
WATCH: float = _CFG["band_watch"]
# features an HR business partner can act on; team drivers are chosen only from these
ACTIONABLE = [
    "compa_ratio",
    "months_since_promo",
    "manager_changed_6m",
    "engagement_score",
    "tenure_months",
    "rating",
    "training_12m",
    "job_level",
]
LGB_PARAMS: dict[str, Any] = _CFG["lightgbm"]


@dataclass
class AttritionResult:
    metrics: dict[str, Any]
    test: pd.DataFrame  # in memory only: carries pid and the score, for the fairness audit
    team_risk: pd.DataFrame
    importance: pd.DataFrame
    leakage_gini: dict[str, float]
    model: Any  # the fitted model behind ``team_risk``, saved with the run
    trained_on: dict[str, Any]


def split_points(months: int) -> tuple[int, int]:
    """Last training and first test month index for a window of ``months``: both move on by a quarter every quarter."""
    shift = (months - REFERENCE_MONTHS) // SNAPSHOT_STEP * SNAPSHOT_STEP
    return TRAIN_LAST_IDX + shift, TEST_FIRST_IDX + shift


def split(df: pd.DataFrame) -> tuple[pd.DataFrame, pd.DataFrame, pd.DataFrame]:
    train_last, test_first = split_points(int(df["month_idx"].max()) + 1)
    snap = df[(df["month_idx"] % SNAPSHOT_STEP == 0) & (df["month_idx"] >= SNAPSHOT_STEP)]
    labelled = snap[snap["label_observed"]]
    train = labelled[labelled["month_idx"] <= train_last]
    test = labelled[labelled["month_idx"] >= test_first]
    latest = df[df["month_idx"] == df["month_idx"].max()]
    return train, test, latest


def split_validation(train: pd.DataFrame) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Part of the training period to fit on, and its last snapshots to compare models on, with the same embargo in between."""
    snaps = sorted(train["month_idx"].unique())[-VALIDATION_SNAPSHOTS:]
    return train[train["month_idx"] <= snaps[0] - EMBARGO], train[train["month_idx"].isin(snaps)]


def _lgb(X: pd.DataFrame, y: pd.Series, seed: int, categorical: Sequence[str] = CATEGORICAL) -> lgb.LGBMClassifier:
    model = lgb.LGBMClassifier(random_state=seed, **LGB_PARAMS)
    model.fit(X, y, categorical_feature=list(categorical))
    return model


def _logistic(features: list[str], numeric: Sequence[str] = NUMERIC, categorical: Sequence[str] = CATEGORICAL) -> Pipeline:
    num = [f for f in features if f in numeric]
    cat = [f for f in features if f in categorical]
    pre = ColumnTransformer(
        [
            ("num", make_pipeline(SimpleImputer(strategy="median", add_indicator=True), StandardScaler()), num),
            ("cat", OneHotEncoder(handle_unknown="ignore", min_frequency=20), cat),
        ]
    )
    return make_pipeline(pre, LogisticRegression(max_iter=2000, C=1.0))


def _metrics(y: np.ndarray, p: np.ndarray) -> dict[str, float | None]:
    k = max(1, int(round(CAPACITY * len(p))))
    top = np.argsort(-p)[:k]
    exits, caught = int(y.sum()), int(y[top].sum())
    hidden = is_small(caught) or is_small(exits - caught) or is_small(k - caught)  # too few people to publish
    return {
        "pr_auc": float(average_precision_score(y, p)),
        "roc_auc": float(roc_auc_score(y, p)),
        "brier": float(brier_score_loss(y, p)),
        "recall_at_capacity": None if hidden else caught / max(1, exits),
        "precision_at_capacity": None if hidden else caught / k,
    }


def choose(train: pd.DataFrame, seed: int) -> tuple[str, dict[str, Any]]:
    """Pick the model on validation snapshots: the simpler one, unless LightGBM's PR-AUC gain has an interval above zero."""
    fit, val = split_validation(train)
    y, groups = val["label"].to_numpy(), val["pid"].to_numpy()
    p_lgb = np.asarray(_lgb(fit[FEATURES], fit["label"], seed).predict_proba(val[FEATURES]))[:, 1]
    p_logit = _logistic(FEATURES).fit(fit[FEATURES], fit["label"]).predict_proba(val[FEATURES])[:, 1]
    lo, hi = cluster_bootstrap(
        groups, lambda i: average_precision_score(y[i], p_lgb[i]) - average_precision_score(y[i], p_logit[i])
    )
    evidence = {
        "fit_snapshots": sorted(int(x) for x in fit["month_idx"].unique()),
        "validation_snapshots": sorted(int(x) for x in val["month_idx"].unique()),
        "validation_rows": int(len(val)),
        "pr_auc": {
            "all_features_logistic": float(average_precision_score(y, p_logit)),
            "lightgbm": float(average_precision_score(y, p_lgb)),
        },
        "lightgbm_minus_logistic_pr_auc_ci": (lo, hi),
    }
    return "lightgbm" if lo > 0 else "all_features_logistic", evidence


def train_and_evaluate(df: pd.DataFrame, seed: int = 42) -> AttritionResult:
    if PROTECTED_COLUMNS & set(FEATURES):
        raise AssertionError("protected attributes must never be model features")
    train, test, latest = split(df)
    gini = leakage.screen(train[FEATURES], train["label"])

    chosen, evidence = choose(train, seed)  # settled before any test figure exists

    y_tr, y_te = train["label"].to_numpy(), test["label"].to_numpy()
    model = _lgb(train[FEATURES], train["label"], seed)
    p_lgb = np.asarray(model.predict_proba(test[FEATURES]))[:, 1]
    tenure_only = _logistic(["tenure_months"]).fit(train[["tenure_months"]], y_tr)
    p_tenure = tenure_only.predict_proba(test[["tenure_months"]])[:, 1]
    logit_all = _logistic(FEATURES).fit(train[FEATURES], y_tr)
    p_logit = logit_all.predict_proba(test[FEATURES])[:, 1]
    base = np.full(len(y_te), y_tr.mean())

    groups = test["pid"].to_numpy()

    def ci(p: np.ndarray, other: np.ndarray | None = None) -> tuple[float, float]:
        if other is None:
            return cluster_bootstrap(groups, lambda i: average_precision_score(y_te[i], p[i]))
        return cluster_bootstrap(
            groups, lambda i: average_precision_score(y_te[i], p[i]) - average_precision_score(y_te[i], other[i])
        )

    models = {"base_rate": base, "tenure_only_logistic": p_tenure, "all_features_logistic": p_logit, "lightgbm": p_lgb}
    metrics: dict[str, Any] = {
        "train_rows": int(len(train)),
        "test_rows": int(len(test)),
        "train_snapshots": sorted(int(x) for x in train["month_idx"].unique()),
        "test_snapshots": sorted(int(x) for x in test["month_idx"].unique()),
        "train_prevalence": float(y_tr.mean()),
        "test_prevalence": float(y_te.mean()),
        "models": {k: _metrics(y_te, v) for k, v in models.items()},
        "pr_auc_ci": {k: ci(v) for k, v in models.items() if k != "base_rate"},
        "logistic_minus_tenure_pr_auc_ci": ci(p_logit, p_tenure),
        "lightgbm_minus_tenure_pr_auc_ci": ci(p_lgb, p_tenure),
        "lightgbm_minus_logistic_pr_auc_ci": ci(p_lgb, p_logit),
    }

    # everyone has the same base-rate score, so its "top 10%" would only reflect the order of the rows
    metrics["models"]["base_rate"] |= {"recall_at_capacity": None, "precision_at_capacity": None}
    metrics["chosen_model"] = chosen
    metrics["selection_rule"] = "logistic unless LightGBM's PR-AUC gain over it on validation snapshots has a 95% CI above zero"
    metrics["selection"] = evidence
    metrics["chosen_minus_tenure_pr_auc_ci"] = metrics[
        "lightgbm_minus_tenure_pr_auc_ci" if chosen == "lightgbm" else "logistic_minus_tenure_pr_auc_ci"
    ]
    metrics["calibration_by_decile"] = _calibration(y_te, models[chosen])  # of the shipped model

    metrics["team_validation"] = team_validation(train, test.assign(p=models[chosen]))

    sample = test[FEATURES].sample(min(4_000, len(test)), random_state=seed)
    contrib = _contributions(model if chosen == "lightgbm" else logit_all, sample, chosen)
    importance = (
        contrib.abs()
        .mean()
        .rename("mean_abs_contribution")
        .rename_axis("feature")
        .reset_index()
        .sort_values("mean_abs_contribution", ascending=False)
        .reset_index(drop=True)
    )

    # refit the chosen model on every labelled snapshot, score the current workforce, aggregate to teams
    labelled = pd.concat([train, test])
    if chosen == "lightgbm":
        final: Any = _lgb(labelled[FEATURES], labelled["label"], seed)
    else:
        final = _logistic(FEATURES).fit(labelled[FEATURES], labelled["label"])
    latest = latest.copy()
    latest["p"] = final.predict_proba(latest[FEATURES])[:, 1]
    team_risk = team_level(latest, _contributions(final, latest[FEATURES], chosen))

    out = test[["pid", "month", "month_idx", "label"]].copy()
    out["p"] = p_lgb if chosen == "lightgbm" else p_logit
    trained_on = {
        "kind": chosen,
        "seed": seed,
        "features": FEATURES,
        "rows": int(len(labelled)),
        "snapshots": sorted(int(x) for x in labelled["month_idx"].unique()),
    }
    return AttritionResult(metrics, out, team_risk, importance, gini, final, trained_on)


def _contributions(model: Any, X: pd.DataFrame, kind: str) -> pd.DataFrame:
    """Per-row contribution of each original feature to the log-odds (SHAP for trees, exact for logistic)."""
    if kind == "lightgbm":
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            values = shap.TreeExplainer(model).shap_values(X)
        if isinstance(values, list):
            values = values[1]
        arr = np.asarray(values)
        arr = arr[..., 1] if arr.ndim == 3 else arr
        return pd.DataFrame(arr, columns=FEATURES, index=X.index)
    pre, lr = model.steps[0][1], model.steps[-1][1]
    Xt = pre.transform(X)
    Xt = Xt.toarray() if hasattr(Xt, "toarray") else np.asarray(Xt)
    linear = (Xt - Xt.mean(axis=0)) * lr.coef_[0]
    names = pre.get_feature_names_out()
    origin = []
    for n in names:
        body = n.split("__", 1)[1]
        body = body.removeprefix("missingindicator_")
        origin.append(next(f for f in FEATURES if body == f or body.startswith(f + "_")))
    return pd.DataFrame(linear, columns=origin, index=X.index).T.groupby(level=0).sum().T[FEATURES]


def _calibration(y: np.ndarray, p: np.ndarray) -> list[dict[str, float | None]]:
    bins = pd.qcut(p, 10, labels=False, duplicates="drop")
    frame = pd.DataFrame({"bin": bins, "y": y, "p": p})
    t = frame.groupby("bin").agg(predicted=("p", "mean"), observed=("y", "mean"), n=("y", "size"))
    hidden = small_rates(t["observed"], t["n"], [pd.Series(0, index=t.index)])  # all deciles add up to a published total
    return [
        {
            "decile": int(b),
            "mean_predicted": float(t["predicted"][b]),
            "observed": None if hidden[b] else float(t["observed"][b]),
            "n": int(t["n"][b]),
        }
        for b in t.index
    ]


def band_for(ratio: float) -> str:
    """Risk band from a team's predicted exit rate over the company's."""
    return "high" if ratio >= HIGH else "watch" if ratio >= WATCH else "normal"


def team_validation(train: pd.DataFrame, test: pd.DataFrame) -> dict[str, Any]:
    """Do the published team bands hold up? Bands from test-set predictions against the exits that followed.

    ``test`` carries the shipped model's out-of-time score ``p``. Snapshots are at least six months apart, so no
    exit is counted twice; intervals resample whole teams. The baseline ranks teams by their own past exit rate.
    """
    snaps: list[int] = []
    for s in sorted(test["month_idx"].unique()):
        if not snaps or s - snaps[-1] >= EMBARGO:
            snaps.append(int(s))
    d = test[test["month_idx"].isin(snaps)]
    company = d.groupby("month_idx").agg(expected=("p", "mean"), observed=("label", "mean"))
    t = d.groupby(["month_idx", "org_unit"], observed=True).agg(n=("p", "size"), expected=("p", "sum"), observed=("label", "sum"))
    t = t[t["n"] >= MIN_CELL].reset_index()
    past = train[train["month_idx"] >= train["month_idx"].max() - 12].groupby("org_unit", observed=True)["label"].mean()
    t["past_rate"] = t["org_unit"].map(past.to_dict()).astype(float)
    t["expected_rate"], t["observed_rate"] = t["expected"] / t["n"], t["observed"] / t["n"]
    t["band"] = [band_for(r) for r in t["expected_rate"] / t["month_idx"].map(company["expected"])]
    t["truly_high"] = t["observed_rate"] >= HIGH * t["month_idx"].map(company["observed"])

    def ratio(i: np.ndarray) -> float:
        s = t.iloc[i].groupby("band")[["observed", "n"]].sum()
        if not {"high", "normal"} <= set(s.index) or not s.loc["normal", "observed"]:
            return float("nan")
        return float((s.loc["high", "observed"] / s.loc["high", "n"]) / (s.loc["normal", "observed"] / s.loc["normal", "n"]))

    def rank(col: str) -> Callable[[np.ndarray], float]:
        return lambda i: float(t[col].iloc[i].corr(t["observed_rate"].iloc[i], method="spearman"))

    teams, every = t["org_unit"].astype(str).to_numpy(), np.arange(len(t))

    def ci(stat: Callable[[np.ndarray], float]) -> list[float] | None:
        lo, hi = cluster_bootstrap(teams, stat)
        return [round(lo, 3), round(hi, 3)] if np.isfinite([lo, hi]).all() else None

    def point(stat: Callable[[np.ndarray], float]) -> float | None:
        v = stat(every)
        return round(v, 3) if np.isfinite(v) else None

    bands = {}
    for b, g in t.groupby("band"):
        obs, n = int(g["observed"].sum()), int(g["n"].sum())
        shown = obs == 0 or obs >= MIN_CELL
        bands[str(b)] = {
            "team_periods": int(len(g)),
            "people": n,
            "expected_exits": round(float(g["expected"].sum()), 1),
            "observed_exits": obs if shown else None,
            "expected_rate": round(float(g["expected"].sum() / n), 4),
            "observed_rate": round(obs / n, 4) if shown else None,
            "share_with_high_observed_rate": round(float(g["truly_high"].mean()), 3),
        }
    complete = {"high", "normal"} <= set(bands) and all(bands[b]["observed_rate"] is not None for b in ("high", "normal"))
    return {
        "snapshots": snaps,
        "bands": bands,
        "high_over_normal": point(ratio) if complete else None,
        "high_over_normal_ci": ci(ratio) if complete else None,
        "rank_correlation": point(rank("expected_rate")),
        "rank_correlation_ci": ci(rank("expected_rate")),
        "rank_correlation_past_rate_baseline": point(rank("past_rate")),
    }


def team_level(latest: pd.DataFrame, contrib: pd.DataFrame) -> pd.DataFrame:
    """Expected six-month voluntary exits per team, plus the three actionable features pushing risk up most."""
    company = latest["p"].mean()
    contrib = contrib[ACTIONABLE]
    rows = []
    for unit, g in latest.groupby("org_unit", observed=True):
        n = len(g)
        drivers = contrib.loc[g.index].mean()
        drivers = drivers[drivers > 0].sort_values(ascending=False)
        rate = float(g["p"].mean())
        band = band_for(rate / company)
        rows.append(
            {
                "org_unit": unit,
                "business_unit": g["business_unit"].iloc[0],
                "headcount": n if n >= MIN_CELL else None,
                "expected_exits_6m": round(float(g["p"].sum()), 1) if n >= MIN_CELL else None,
                "expected_rate_6m": round(rate, 4) if n >= MIN_CELL else None,
                "band": band if n >= MIN_CELL else "suppressed",
                "top_drivers": ", ".join(drivers.index[:3]) if n >= MIN_CELL else None,
                "as_of": str(latest["month"].iloc[0].date()),
            }
        )
    table = pd.DataFrame(rows).astype({"headcount": "Int64"})
    return table.sort_values("expected_rate_6m", ascending=False, na_position="last")


def save(result: AttritionResult, out: Path = OUTPUTS) -> None:
    out.mkdir(parents=True, exist_ok=True)
    (out / "attrition_metrics.json").write_text(json.dumps({**result.metrics, "leakage_gini": result.leakage_gini}, indent=2))
    result.team_risk.to_parquet(out / "attrition_team_risk.parquet", index=False)
    result.importance.to_parquet(out / "attrition_importance.parquet", index=False)
