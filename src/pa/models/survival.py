"""Time-to-exit models, and recovery of the planted attrition drivers.

Two views of the same data:

* a discrete-time hazard model (logistic regression on employee-months), which has the same
  functional form as the generator, so its coefficients can be compared to the planted ones; and
* a Cox model with time-varying covariates on the tenure time scale, the standard HR survival view,
  plus Kaplan-Meier retention curves by hire cohort.

Two planted terms cannot be recovered and the report says so: individual frailty and the team effect
are unobserved, and engagement is seen only through a noisy, lagged quarterly survey. Omitted
heterogeneity attenuates the other coefficients towards zero.
"""

from __future__ import annotations

import json
import warnings
from pathlib import Path
from typing import Any

import duckdb
import numpy as np
import pandas as pd
import statsmodels.api as sm
from lifelines import CoxTimeVaryingFitter, KaplanMeierFitter

from pa.config import OUTPUTS, WAREHOUSE, Planted
from pa.suppress import small_rates, suppress

TERMS = {
    "low_pay_per_tenth": "low_pay_per_tenth",
    "stagnation_36m": "stagnation_36m",
    "manager_change_6m": "manager_change_6m",
    "engagement_per_sd": "engagement_z",
    "first_year": "first_year",
    "long_tenure_60m": "long_tenure_60m",
    "april": "april",
    "january": "january",
    "source_referral_first_year": "referral_first_year",
    "source_agency_first_year": "agency_first_year",
}


def person_months(db: Path = WAREHOUSE) -> pd.DataFrame:
    con = duckdb.connect(str(db), read_only=True)
    try:
        df = con.execute("""
            SELECT pid, month, month(month) AS cal, country, compa_ratio, tenure_months, months_since_promo,
                   manager_changed_6m, engagement_score, hire_source,
                   CAST(exited_in_month AND exit_type = 'Voluntary' AS INTEGER) AS event,
                   CAST(exited_in_month AND exit_type = 'Involuntary' AS INTEGER) AS censored_exit
            FROM fct_employee_month WHERE NOT hired_in_month
            ORDER BY person_no, month  -- fixed order, whatever the key: the Cox subsample must be reproducible
        """).df()
    finally:
        con.close()
    eng = df["engagement_score"]
    df["engagement_missing"] = eng.isna().astype(int)
    df["engagement_z"] = ((eng - eng.mean()) / eng.std()).fillna(0.0)
    df["low_pay_per_tenth"] = np.clip((1.0 - df["compa_ratio"]) / 0.1, -2, 3)
    df["stagnation_36m"] = (df["months_since_promo"] >= 36).astype(int)
    df["manager_change_6m"] = df["manager_changed_6m"].astype(int)
    df["first_year"] = (df["tenure_months"] < 12).astype(int)
    df["long_tenure_60m"] = (df["tenure_months"] >= 60).astype(int)
    df["april"] = (df["cal"] == 4).astype(int)
    df["january"] = (df["cal"] == 1).astype(int)
    df["referral_first_year"] = ((df["hire_source"] == "Referral") & (df["first_year"] == 1)).astype(int)
    df["agency_first_year"] = ((df["hire_source"] == "Agency") & (df["first_year"] == 1)).astype(int)
    return df


def recover(df: pd.DataFrame, planted: Planted | None = None) -> pd.DataFrame:
    """Discrete-time hazard: each driver's coefficient, next to the value the generator planted if there is one."""
    cols = list(TERMS.values()) + ["engagement_missing"]
    X = pd.concat([df[cols], pd.get_dummies(df["country"], prefix="c", drop_first=True, dtype=int)], axis=1)
    fit = sm.Logit(df["event"], sm.add_constant(X.astype(float))).fit(disp=False, maxiter=200)
    ci = fit.conf_int()
    rows = []
    for name, col in TERMS.items():
        est, lo, hi = float(fit.params[col]), float(ci.loc[col, 0]), float(ci.loc[col, 1])
        found = {"estimate": round(est, 3), "ci_low": round(lo, 3), "ci_high": round(hi, 3)}
        if planted is None:
            rows.append({"term": name, **found})
            continue
        truth = float(getattr(planted, name))
        rows.append(
            {
                "term": name,
                "planted": truth,
                **found,
                "same_sign": bool(np.sign(est) == np.sign(truth)),
                "ci_covers_planted": bool(lo <= truth <= hi),
                "ratio_to_planted": round(est / truth, 2),
            }
        )
    return pd.DataFrame(rows)


def cox(df: pd.DataFrame, sample_frac: float = 0.35, seed: int = 0) -> pd.DataFrame:
    """Cox model on tenure time; tenure dummies are absorbed by the baseline hazard."""
    rng = np.random.default_rng(seed)
    pids = df["pid"].unique()
    keep = set(rng.choice(pids, int(len(pids) * sample_frac), replace=False))
    d = df[df["pid"].isin(keep)].copy()
    d["start"] = d["tenure_months"].astype(float)
    d["stop"] = d["start"] + 1.0
    cols = ["low_pay_per_tenth", "stagnation_36m", "manager_change_6m", "engagement_z", "april", "january"]
    ctv = CoxTimeVaryingFitter(penalizer=0.001)
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        ctv.fit(
            d[["pid", "start", "stop", "event", *cols]],
            id_col="pid",
            event_col="event",
            start_col="start",
            stop_col="stop",
            show_progress=False,
        )
    s = ctv.summary
    return pd.DataFrame(
        {
            "covariate": cols,
            "log_hr": s.loc[cols, "coef"].round(3).to_numpy(),
            "hazard_ratio": s.loc[cols, "exp(coef)"].round(3).to_numpy(),
            "p_value": s.loc[cols, "p"].round(4).to_numpy(),
        }
    )


def km_by_source(db: Path = WAREHOUSE) -> pd.DataFrame:
    """Kaplan-Meier voluntary retention of in-period external hires, by hire source, at 6/12/24 months."""
    con = duckdb.connect(str(db), read_only=True)
    try:
        h = con.execute("""
            SELECT w.hire_source, date_diff('day', w.hire_date, coalesce(w.termination_date, (SELECT max(month_end) FROM dim_date))) / 30.44 AS months,
                   CAST(w.termination_type = 'Voluntary' AS INTEGER) AS event
            FROM stg_workers w WHERE w.hire_source <> 'Pre-migration'
        """).df()
    finally:
        con.close()
    rows = []
    for src, g in h.groupby("hire_source"):
        km = KaplanMeierFitter().fit(g["months"], g["event"].fillna(0))
        rows.append(
            {"hire_source": src, "hires": len(g), **{f"retained_{t}m": round(float(km.predict(t)), 3) for t in (6, 12, 24)}}
        )
    out = pd.DataFrame(rows).sort_values("retained_12m", ascending=False)
    curves = [c for c in out.columns if c.startswith("retained_")]
    for c in curves:
        out[c] = out[c].mask(small_rates(out[c], out["hires"]))
    return suppress(out, "hires", ["hires", *curves]).drop(columns="suppressed")


def run(db: Path = WAREHOUSE, out: Path = OUTPUTS, planted: Planted | None = None) -> dict[str, Any]:
    df = person_months(db)
    rec = recover(df, planted)
    cx = cox(df)
    km = km_by_source(db)
    rec.to_parquet(out / "survival_recovery.parquet", index=False)
    km.to_parquet(out / "retention_by_source.parquet", index=False)
    summary = {
        "person_months": int(len(df)),
        "voluntary_events": int(df["event"].sum()),
        "recovery": rec.to_dict("records"),
        "cox": cx.to_dict("records"),
        "km_by_source": km.astype(object).where(km.notna(), None).to_dict("records"),
    }
    (out / "survival_metrics.json").write_text(json.dumps(summary, indent=2))
    return summary
