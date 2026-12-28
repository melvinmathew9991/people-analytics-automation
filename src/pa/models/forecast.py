"""Headcount forecast per business unit and for the company, with ranges.

Four simple methods are compared in a rolling-origin backtest. "No change" (naive) is published unless the best of the others has
a clearly lower error (MASE): the same idea as for the attrition model, where the simpler one stays unless the gain is clear.
Ranges come from the size of that method's own past errors at each step ahead, so no error distribution is assumed. In the
backtest each range uses only errors already known at that point, so the published coverage is a fair test of the ranges.
"""

from __future__ import annotations

import json
import math
import warnings
from pathlib import Path
from typing import Any

import duckdb
import numpy as np
import pandas as pd
from statsmodels.tsa.holtwinters import ExponentialSmoothing

from pa.config import OUTPUTS, SETTINGS, WAREHOUSE

_CFG: dict[str, Any] = SETTINGS["forecast"]
HORIZON: int = _CFG["horizon"]
FIRST_ORIGIN: int = _CFG["first_origin"]
CALIBRATION_ORIGIN: int = _CFG["first_calibration_origin"]
LEVEL: float = _CFG["interval_level"]
COMPANY = "All"


def series(db: Path = WAREHOUSE) -> pd.DataFrame:
    con = duckdb.connect(str(db), read_only=True)
    try:
        return con.execute("""SELECT month, business_unit, sum(headcount_end) AS headcount
                              FROM mart_unit_month GROUP BY ALL ORDER BY business_unit, month""").df()
    finally:
        con.close()


def _forecasts(y: np.ndarray, h: int) -> dict[str, np.ndarray]:
    drift = (y[-1] - y[0]) / (len(y) - 1)
    out = {
        "naive": np.repeat(y[-1], h),
        "seasonal_naive": y[-12:][:h],  # value 12 months earlier
        "drift": y[-1] + drift * np.arange(1, h + 1),
    }
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        fit = ExponentialSmoothing(y, trend="add", damped_trend=True).fit()
    out["ets_damped"] = fit.forecast(h)
    return out


def _scale(y: np.ndarray) -> float:
    return float(np.mean(np.abs(np.diff(y))))  # in-sample one-step naive MAE


def backtest(df: pd.DataFrame, first_origin: int = FIRST_ORIGIN) -> pd.DataFrame:
    """Every past forecast next to what happened: one row per unit, origin, method and step ahead."""
    rows = []
    for bu, g in df.groupby("business_unit"):
        y = g["headcount"].to_numpy(dtype=float)
        for origin in range(first_origin, len(y) - HORIZON + 1):
            scale = _scale(y[:origin])
            if scale == 0:
                continue  # flat training series: MASE is undefined, so this origin is not scored
            for name, f in _forecasts(y[:origin], HORIZON).items():
                for step, (actual, value) in enumerate(zip(y[origin : origin + HORIZON], f, strict=True), start=1):
                    rows.append((bu, origin, name, step, float(actual), float(value), scale))
    return pd.DataFrame(rows, columns=["business_unit", "origin", "model", "step", "actual", "forecast", "scale"])


def evaluate(df: pd.DataFrame) -> pd.DataFrame:
    """Mean absolute scaled error of each past forecast."""
    return scores(backtest(df))


def scores(bt: pd.DataFrame) -> pd.DataFrame:
    err = bt.assign(mase=(bt["actual"] - bt["forecast"]).abs())
    keys = ["business_unit", "origin", "model"]
    out = err.groupby(keys, sort=False).agg(mase=("mase", "mean"), scale=("scale", "first")).reset_index()
    out["mase"] = out["mase"] / out["scale"]
    return out[[*keys, "mase"]]


def choose(ev: pd.DataFrame, seed: int = 0) -> tuple[str, dict[str, Any]]:
    """No change, unless the best other method's error is lower with a 95% interval below zero.

    Forecasts made in neighbouring months overlap, so the interval draws blocks of ``HORIZON`` months in a row, for all units together.
    """
    by_origin = ev.pivot_table(index="origin", columns="model", values="mase", aggfunc="mean")
    rival = str(by_origin.drop(columns="naive").mean().idxmin())
    diff = (by_origin[rival] - by_origin["naive"]).to_numpy()
    n, block = len(diff), min(HORIZON, len(diff))
    starts = np.random.default_rng(seed).integers(0, n - block + 1, (2000, math.ceil(n / block)))
    picks = (starts[:, :, None] + np.arange(block)).reshape(2000, -1)[:, :n]
    lo, hi = np.percentile(diff[picks].mean(axis=1), [2.5, 97.5])
    evidence = {
        "rule": "no change unless the best other method's MASE is lower with a 95% CI below zero",
        "compared": rival,
        "mase_minus_naive": round(float(diff.mean()), 3),
        "mase_minus_naive_ci": [round(float(lo), 3), round(float(hi), 3)],
    }
    return rival if hi < 0 else "naive", evidence


def company(bt: pd.DataFrame, df: pd.DataFrame) -> pd.DataFrame:
    """The same backtest for the sum of the unit forecasts. Unit ranges cannot be added up, so the company needs its own."""
    total = df.groupby("month")["headcount"].sum().sort_index().to_numpy(dtype=float)
    keys = ["origin", "model", "step"]
    t = (
        bt.groupby(keys)
        .agg(actual=("actual", "sum"), forecast=("forecast", "sum"), units=("business_unit", "nunique"))
        .reset_index()
    )
    t = t[t["units"] == df["business_unit"].nunique()].drop(columns="units")
    t["scale"] = [_scale(total[:o]) for o in t["origin"]]
    return t[t["scale"] > 0].assign(business_unit=COMPANY)


def half_width(bt: pd.DataFrame, origin: int, step: int) -> float:
    """Range at ``step`` months ahead, in units of the series' scale, from forecasts whose outcome was known at ``origin``."""
    known = bt[(bt["step"] == step) & (bt["origin"] + step <= origin)]
    if known.empty:
        return float("nan")
    err = ((known["actual"] - known["forecast"]).abs() / known["scale"]).to_numpy()
    q = min(1.0, math.ceil((len(err) + 1) * LEVEL) / len(err))  # small-sample correction
    return float(np.quantile(err, q, method="higher"))


def coverage(bt: pd.DataFrame) -> pd.DataFrame:
    """Was the actual value inside the range? One row per scored forecast."""
    scored = bt[bt["origin"] >= FIRST_ORIGIN].copy()
    width = {(o, s): half_width(bt, o, s) for o, s in scored[["origin", "step"]].drop_duplicates().itertuples(index=False)}
    half = np.array([width[o, s] for o, s in zip(scored["origin"], scored["step"], strict=True)]) * scored["scale"]
    return scored.assign(inside=(scored["actual"] - scored["forecast"]).abs() <= half)


def future(history: dict[str, np.ndarray], bt: pd.DataFrame, model: str, last: pd.Timestamp) -> list[dict[str, Any]]:
    """The published forecast: ``history`` holds the series whose forecasts are added up, keyed by unit."""
    value = sum(_forecasts(y, HORIZON)[model] for y in history.values())
    total = np.sum(list(history.values()), axis=0)
    rows = []
    for step in range(1, HORIZON + 1):
        v, half = float(value[step - 1]), half_width(bt, len(total), step) * _scale(total)  # type: ignore[index]
        rows.append(
            {
                "month": last + pd.DateOffset(months=step),
                "forecast_headcount": round(v),
                "forecast_low": max(0, round(v - half)),
                "forecast_high": round(v + half),
            }
        )
    return rows


def run(db: Path = WAREHOUSE, out: Path = OUTPUTS) -> dict[str, Any]:
    df = series(db)
    bt = backtest(df, CALIBRATION_ORIGIN)
    ev = scores(bt[bt["origin"] >= FIRST_ORIGIN])
    means = ev.groupby("model")["mase"].agg(["mean", "median"]).sort_values("mean")
    chosen, evidence = choose(ev)
    summary = means.round(3)
    by_bu = ev.pivot_table(index="business_unit", columns="model", values="mase", aggfunc="mean").round(3)

    units = bt[bt["model"] == chosen]
    whole = company(units, df)
    history = {str(bu): g["headcount"].to_numpy(dtype=float) for bu, g in df.groupby("business_unit")}
    last = df["month"].max()
    rows = [{"business_unit": bu, **r} for bu, y in history.items() for r in future({bu: y}, units, chosen, last)]
    pd.DataFrame(rows).to_parquet(out / "headcount_forecast.parquet", index=False)
    df.to_parquet(out / "headcount_history.parquet", index=False)
    held, held_company = coverage(units), coverage(whole)
    result = {
        "horizon_months": HORIZON,
        "origins": int(ev["origin"].nunique()),
        "mean_mase": summary["mean"].to_dict(),
        "median_mase": summary["median"].to_dict(),
        "best_model": str(means.index[0]),
        "published_model": chosen,
        "selection": evidence,
        "by_business_unit": by_bu.to_dict("index"),
        "intervals": {
            "level": LEVEL,
            "coverage": round(float(held["inside"].mean()), 3),
            "forecasts_checked": int(len(held)),
            "coverage_by_step": {str(k): round(float(v), 3) for k, v in held.groupby("step")["inside"].mean().items()},
            "coverage_by_unit": {str(k): round(float(v), 3) for k, v in held.groupby("business_unit")["inside"].mean().items()},
            "company_coverage": round(float(held_company["inside"].mean()), 3),
        },
        "company": [{**r, "month": r["month"].strftime("%Y-%m-%d")} for r in future(history, whole, chosen, last)],
    }
    (out / "forecast.json").write_text(json.dumps(result, indent=2))
    return result
