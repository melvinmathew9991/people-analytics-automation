"""Headcount forecast per business unit, judged by rolling-origin MASE against simple baselines."""

from __future__ import annotations

import json
import warnings
from pathlib import Path
from typing import Any

import duckdb
import numpy as np
import pandas as pd
from statsmodels.tsa.holtwinters import ExponentialSmoothing

from pa.config import OUTPUTS, WAREHOUSE

HORIZON = 6
FIRST_ORIGIN = 36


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


def evaluate(df: pd.DataFrame) -> pd.DataFrame:
    rows = []
    for bu, g in df.groupby("business_unit"):
        y = g["headcount"].to_numpy(dtype=float)
        for origin in range(FIRST_ORIGIN, len(y) - HORIZON + 1):
            train, actual = y[:origin], y[origin : origin + HORIZON]
            scale = np.mean(np.abs(np.diff(train)))  # in-sample one-step naive MAE
            if scale == 0:
                continue  # flat training series: MASE is undefined, so this origin is not scored
            for name, f in _forecasts(train, HORIZON).items():
                rows.append(
                    {"business_unit": bu, "origin": origin, "model": name, "mase": float(np.mean(np.abs(actual - f)) / scale)}
                )
    return pd.DataFrame(rows)


def run(db: Path = WAREHOUSE, out: Path = OUTPUTS) -> dict[str, Any]:
    df = series(db)
    ev = evaluate(df)
    summary = ev.groupby("model")["mase"].agg(["mean", "median"]).round(3).sort_values("mean")
    by_bu = ev.pivot_table(index="business_unit", columns="model", values="mase", aggfunc="mean").round(3)
    future = []
    for bu, g in df.groupby("business_unit"):
        y = g["headcount"].to_numpy(dtype=float)
        fc = _forecasts(y, HORIZON)["ets_damped"]
        last = g["month"].max()
        for i, v in enumerate(fc, start=1):
            future.append({"business_unit": bu, "month": last + pd.DateOffset(months=i), "forecast_headcount": round(float(v))})
    pd.DataFrame(future).to_parquet(out / "headcount_forecast.parquet", index=False)
    df.to_parquet(out / "headcount_history.parquet", index=False)
    best = summary.index[0]
    result = {
        "horizon_months": HORIZON,
        "origins": int(ev["origin"].nunique()),
        "mean_mase": summary["mean"].to_dict(),
        "median_mase": summary["median"].to_dict(),
        "best_model": best,
        "ets_beats_naive": bool(summary.loc["ets_damped", "mean"] < summary.loc["naive", "mean"]),
        "by_business_unit": by_bu.to_dict("index"),
    }
    (out / "forecast.json").write_text(json.dumps(result, indent=2))
    return result
