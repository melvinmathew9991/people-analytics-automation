"""Pay-equity framework in the shape of the EU Pay Transparency Directive.

For each category of workers (job family x level) it reports the raw gender pay gap and the gap left
after objective, gender-neutral factors (country, tenure, last rating). An adjusted gap of 5% or more
is flagged for a joint pay assessment. Categories with fewer than ``MIN_CELL`` people of either gender
are suppressed rather than reported.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import duckdb
import numpy as np
import pandas as pd
import statsmodels.formula.api as smf

from pa.config import MIN_CELL, OUTPUTS, SETTINGS, WAREHOUSE, Planted

FLAG: float = SETTINGS["pay_equity"]["flag_gap"]


def latest_population(db: Path = WAREHOUSE) -> pd.DataFrame:
    con = duckdb.connect(str(db), read_only=True)
    try:
        return con.execute("""
            SELECT pid, job_family, job_level, job_family || '|' || job_level AS category, country,
                   pay_eur, least(tenure_months / 12.0, 10) AS tenure_years, rating
            FROM fct_employee_month
            WHERE active_end AND month = (SELECT max(month) FROM dim_date)
            ORDER BY person_no
        """).df()
    finally:
        con.close()


SYNTHETIC_CONTROLS = [
    ("C(country)", "country"),
    ("tenure_years", "tenure_years"),
    ("rating_f", "rating_f"),
    ("rating_missing", "rating_missing"),
]


def gap_estimate(g: pd.DataFrame, controls: list[tuple[str, str]], pay_col: str) -> dict[str, Any]:
    """Raw and adjusted gender pay gap for one category of workers.

    ``g`` needs ``female`` (0/1), ``log_pay``, ``pay_col`` and the control columns. The adjusted gap is
    1 - exp(b) for the ``female`` coefficient of an OLS of log pay on female plus the controls, with
    HC3 robust standard errors. A positive gap means women are paid less.

    Guards against a design HC3 cannot handle (an observation with leverage 1): controls constant in
    the category are left out; a binary control held by fewer than two people is left out; and people
    alone in their level of a categorical control are left out, since their own dummy fits them exactly
    and they carry no information about the gap. HC1 is the fallback if HC3 is still not finite.
    """
    g = g.copy()
    dropped_singletons = 0
    for term, col in controls:
        if term.startswith("C("):
            sizes = g[col].map(g[col].value_counts())
            dropped_singletons += int((sizes < 2).sum())
            g = g[sizes >= 2]
    raw = 1 - g.loc[g.female == 1, pay_col].mean() / g.loc[g.female == 0, pay_col].mean()
    terms = []
    for term, col in controls:
        if g[col].nunique() <= 1:
            continue  # constant controls would make the design singular
        if set(g[col].dropna().unique()) <= {0, 1} and min(g[col].sum(), (1 - g[col]).sum()) < 2:
            continue
        terms.append(term)
    model = smf.ols("log_pay ~ " + " + ".join(["female", *terms]), data=g)
    se_type = "HC3"
    fit = model.fit(cov_type=se_type)
    if not np.isfinite(fit.conf_int().loc["female"]).all():
        se_type = "HC1"
        fit = model.fit(cov_type=se_type)
    b, (lo, hi) = fit.params["female"], fit.conf_int().loc["female"]
    return {
        "raw_gap": float(raw),
        "adjusted_gap": float(1 - np.exp(b)),
        "adjusted_ci_low": float(1 - np.exp(hi)),
        "adjusted_ci_high": float(1 - np.exp(lo)),
        "p_value": float(fit.pvalues["female"]),
        "se_type": se_type,
        "n_used": int(len(g)),
        "dropped_singletons": dropped_singletons,
    }


def analyse(pop: pd.DataFrame, protected: pd.DataFrame, planted: Planted | None = None) -> pd.DataFrame:
    """One row per category. ``planted`` adds the true gap to compare with; real data has none."""
    d = pop.merge(protected[["pid", "gender"]], on="pid", how="left")
    d["female"] = (d["gender"] == "Female").astype(int)
    d["log_pay"] = np.log(d["pay_eur"])
    d["rating_missing"] = d["rating"].isna().astype(int)
    d["rating_f"] = d["rating"].fillna(3)
    rows = []
    for cat, g in d.groupby("category"):
        n_f, n_m = int(g["female"].sum()), int((1 - g["female"]).sum())
        base = {"category": cat, "n_female": n_f, "n_male": n_m}
        truth = None if planted is None else 1 - np.exp(-planted.pay_gap_planted.get(cat, planted.pay_gap_default))
        if truth is not None:
            base["planted_gap_pct"] = round(100 * truth, 2)
        if min(n_f, n_m) < MIN_CELL:
            rows.append({**base, "n_female": None, "n_male": None, "status": "suppressed"})
            continue
        est = gap_estimate(g, SYNTHETIC_CONTROLS, "pay_eur")
        adj, adj_lo, adj_hi = est["adjusted_gap"], est["adjusted_ci_low"], est["adjusted_ci_high"]
        rows.append(
            {
                **base,
                "status": "flag" if adj >= FLAG else "ok",
                "raw_gap_pct": round(100 * est["raw_gap"], 2),
                "adjusted_gap_pct": round(100 * adj, 2),
                "adjusted_ci_low_pct": round(100 * adj_lo, 2),
                "adjusted_ci_high_pct": round(100 * adj_hi, 2),
                **({} if truth is None else {"ci_covers_planted": bool(adj_lo <= truth <= adj_hi)}),
                "p_value": round(est["p_value"], 4),
                "se_type": est["se_type"],
            }
        )
    return pd.DataFrame(rows).astype({"n_female": "Int64", "n_male": "Int64"})


def run(protected: pd.DataFrame, db: Path = WAREHOUSE, out: Path = OUTPUTS, planted: Planted | None = None) -> dict[str, Any]:
    table = analyse(latest_population(db), protected, planted)
    table.to_parquet(out / "pay_equity.parquet", index=False)
    reported = table[table["status"] != "suppressed"]
    recovery = {}
    if planted is not None:
        recovery = {
            "planted_flag_categories": sorted(k for k, v in planted.pay_gap_planted.items() if 1 - np.exp(-v) >= FLAG),
            "ci_coverage_rate": round(float(reported["ci_covers_planted"].mean()), 3),
        }
    result = {
        "categories": int(len(table)),
        "reported": int(len(reported)),
        "suppressed": int((table["status"] == "suppressed").sum()),
        "flagged": reported.loc[reported["status"] == "flag", "category"].tolist(),
        **recovery,
        "table": table.astype(object).where(table.notna(), None).to_dict("records"),
    }
    (out / "pay_equity.json").write_text(json.dumps(result, indent=2, default=str))
    return result
