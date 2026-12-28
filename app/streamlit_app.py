"""People analytics dashboard on real public records, with the simulated company in one labelled tab.

Reads only the aggregated, suppressed outputs in ``data/outputs``. Run: ``streamlit run app/streamlit_app.py``.
"""

from __future__ import annotations

import json
import os
import sys
from functools import partial
from pathlib import Path

import altair as alt
import pandas as pd
import streamlit as st

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from pa.kpis import catalogue, latest  # noqa: E402

OUT = Path(os.environ.get("PA_OUTPUTS", ROOT / "data" / "outputs"))

st.set_page_config(page_title="People Analytics", page_icon="📊", layout="wide")


@st.cache_data
def pq(name: str) -> pd.DataFrame:
    p = OUT / name
    return pd.read_parquet(p) if p.exists() else pd.DataFrame()


@st.cache_data
def js(name: str) -> dict:
    p = OUT / name
    try:
        return json.loads(p.read_text())
    except (OSError, json.JSONDecodeError):
        return {}


def fmt(v: object, unit: str) -> str:
    if v is None or pd.isna(v):
        return "–"
    v = float(v)
    return {
        "rate": f"{v:.1%}",
        "eur": f"€{v:,.0f}",
        "days": f"{v:.0f}",
        "people": f"{v:,.0f}",
        "score": f"{v:.2f}",
        "ratio": f"{v:.3f}",
    }.get(unit, f"{v:.2f}")


def delta(v: object, unit: str) -> str | None:
    if v is None or pd.isna(v):
        return None
    v = float(v)
    return f"{100 * v:+.1f} pts" if unit == "rate" else f"{v:+,.2f}" if unit in ("score", "ratio") else f"{v:+,.0f}"


GREY, RED = "#9c9c9c", "#f0605f"  # for comparison; only for a breached limit
BLUE = "#4a9bf5"  # the one neutral series colour; real-data charts never colour by gender or group
TEXT = "#e8ebef"  # labels inside charts; the same as textColor in .streamlit/config.toml
OPM_LABELS = {
    "headcount": "Headcount",
    "quit_rate_12m": "Quit rate (rolling 12 months)",
    "retirement_rate_12m": "Retirement rate (rolling 12 months)",
    "rif_or_termination_rate_12m": "Layoff or termination rate (rolling 12 months)",
    "separation_rate_12m": "All separations except transfers (rolling 12 months)",
    "new_hires_12m": "New hires (rolling 12 months)",
}
MODEL_LABELS = {
    "tenure_only_logistic": "Tenure only",
    "all_features_logistic": "Logistic, all features",
    "lightgbm": "LightGBM",
}


def interval_chart(
    d: pd.DataFrame, y: str, title: str, order: list[str], fmt_: str, ref: float, height: int = 32
) -> alt.LayerChart:
    """Estimate with its 95% interval per row (columns value, lo, hi), and a dashed reference line."""
    tip = [alt.Tooltip(f"{y}:N", title=y.replace("_", " "))] + [
        alt.Tooltip(f"{c}:Q", title=t, format=fmt_) for c, t in (("value", "estimate"), ("lo", "95% low"), ("hi", "95% high"))
    ]
    base = alt.Chart(d).encode(y=alt.Y(f"{y}:N", sort=order, title=None, axis=alt.Axis(labelLimit=220)), tooltip=tip)
    rule = alt.Chart(pd.DataFrame({"x": [ref]})).mark_rule(strokeDash=[4, 4], color="#8a8a8a").encode(x="x:Q")
    ci = base.mark_rule(color=BLUE, strokeWidth=2).encode(
        x=alt.X("lo:Q", title=title, axis=alt.Axis(format=fmt_, tickCount=8)), x2="hi:Q"
    )
    dot = base.mark_circle(color=BLUE, size=80, opacity=1).encode(x="value:Q")
    return (rule + ci + dot).properties(height=alt.Step(height))


def opm_view() -> None:
    k, seg, summary = pq("opm/opm_kpis.parquet"), pq("opm/opm_segments.parquet"), js("opm/opm_summary.json")
    if k.empty or seg.empty or not summary:
        st.info("Not run yet: `python -m pa opm`.")
        return
    last = k["month"].max()
    now = k[(k["unit"] == "All") & (k["month"] == last)].set_index("kpi")["value"]
    st.caption(f"US federal civilian workforce, {last:%B %Y}. Rates cover the previous 12 months.")
    for col, (label, value) in zip(
        st.columns(4),
        [
            ("Headcount", f"{now['headcount']:,.0f}"),
            ("Quit rate", f"{now['quit_rate_12m']:.1%}"),
            ("Retirement rate", f"{now['retirement_rate_12m']:.1%}"),
            ("All separations", f"{now['separation_rate_12m']:.1%}"),
        ],
        strict=True,
    ):
        col.metric(label, value)
    left, right = st.columns(2)
    # departments whose latest month is large enough to publish
    big = k[(k["kpi"] == "headcount") & (k["month"] == last) & ~k["suppressed"]].sort_values("value", ascending=False)["unit"]
    dept = left.selectbox(
        "Department", ["All", *big[big != "All"]], format_func=lambda u: "All federal" if u == "All" else u.title()
    )
    kpi = right.selectbox("Measure", list(OPM_LABELS), format_func=OPM_LABELS.get)
    rate = "rate" in kpi
    d = k[(k["unit"] == dept) & (k["kpi"] == kpi)].dropna(subset=["value"])
    st.altair_chart(
        alt.Chart(d)
        .mark_line(color=BLUE, strokeWidth=2, point=alt.OverlayMarkDef(size=60, opacity=0))
        .encode(
            x=alt.X("month:T", title=None, axis=alt.Axis(format="%b %Y", tickCount=8)),
            y=alt.Y(
                "value:Q", title=OPM_LABELS[kpi], scale=alt.Scale(zero=rate), axis=alt.Axis(format=".0%" if rate else ",.0f")
            ),
            tooltip=[alt.Tooltip("month:T", format="%B %Y"), alt.Tooltip("value:Q", format=".1%" if rate else ",.0f")],
        )
    )
    st.subheader("Who quits")
    names = {"length_of_service": "Length of service", "age_bracket": "Age", "supervisory": "Supervisory status"}
    names["occupational_category"] = "Occupation"
    dim = st.selectbox("Group by", list(names), format_func=names.get)
    s = seg[(seg["period"] == "latest_12m") & (seg["dimension"] == dim) & ~seg["suppressed"]].copy()
    s = s.assign(value=s["quit_rate"], lo=s["quit_rate_ci_low"], hi=s["quit_rate_ci_high"], group=s["segment"])
    if dim == "length_of_service":
        order = ["<1", "1-2", "3-4", "5-9", "10-19", "20+"]
    elif dim == "age_bracket":
        order = ["LESS THAN 20", *sorted(x for x in s["group"] if x[0].isdigit())]
    else:
        order = s.sort_values("value", ascending=False)["group"].tolist()
    order += sorted(set(s["group"]) - set(order))
    st.altair_chart(
        interval_chart(s, "group", "quit rate, latest 12 months (dashed: all federal)", order, ".0%", now["quit_rate_12m"])
    )
    st.caption(f"Descriptive rates, not causes. {summary['source']}")


def mcg_view() -> None:
    m, grades = js("mcg/mcg_pay_equity.json"), pq("mcg/mcg_pay_equity_grades.parquet")
    if not m or grades.empty:
        st.info("Not run yet: `python -m pa mcg`.")
        return
    year = m["latest_year"]
    now, div = m["pooled_by_year"][str(year)], m["sensitivity"]["division_instead_of_department"]
    st.caption(f"Montgomery County, Maryland, {now['employees']:,} employees in {year}. Positive gap = women paid less.")
    for col, (label, r, key) in zip(
        st.columns(3),
        [
            ("Raw gap", now, "raw"),
            ("Adjusted for grade and department", now, "adjusted"),
            ("Adjusted for grade and division", div, "adjusted"),
        ],
        strict=True,
    ):
        col.metric(label, f"{r[f'{key}_gap_pct']:.1f}%")
        if key == "adjusted":
            col.caption(f"95% CI {r['adjusted_ci_low_pct']:.1f}% to {r['adjusted_ci_high_pct']:.1f}%")
    if div["adjusted_ci_low_pct"] <= 0 <= div["adjusted_ci_high_pct"]:
        st.warning("Not a robust finding: comparing people within the same division instead of department removes the gap.")
    cols = {"adjusted_gap_pct": "value", "adjusted_ci_low_pct": "lo", "adjusted_ci_high_pct": "hi"}
    trend = pd.DataFrame(m["pooled_by_year"]).T.rename(columns=cols).rename_axis("year").reset_index()
    st.subheader("Adjusted gap by year")
    title = "adjusted gap %, grade and department"
    st.altair_chart(interval_chart(trend[["year", "value", "lo", "hi"]], "year", title, sorted(trend["year"]), ".1f", 0))
    st.subheader(f"By pay grade, {year}")
    st.caption(
        f"{m['grades_reported']} of {m['grades']} grades have at least 10 women and 10 men. In {m['grades_ci_excludes_zero']} the "
        f"interval excludes zero; about {m['expected_by_chance_at_95pct']} would by chance alone. A 5% flag on its own is not evidence."
    )
    shown = grades[grades["status"] != "suppressed"].drop(columns=["se_type", "dropped_singletons", "p_value"])
    shown["evidence"] = shown["evidence"].map(
        {"ci_excludes_zero": "Interval excludes zero", "ci_includes_zero": "Not conclusive"}
    )
    shown["status"] = shown["status"].map({"flag": "Women 5%+ less", "flag_reverse": "Women 5%+ more", "ok": "Under 5%"})
    st.dataframe(
        shown.sort_values("adjusted_gap_pct", ascending=False),
        hide_index=True,
        column_config={
            "grade": "Grade",
            "n_female": "Women",
            "n_male": "Men",
            "status": "Gap size",
            "evidence": "Evidence",
            "raw_gap_pct": "Raw gap, %",
            "adjusted_gap_pct": "Adjusted gap, %",
            "adjusted_ci_low_pct": "95% low",
            "adjusted_ci_high_pct": "95% high",
        },
    )
    st.caption(f"No tenure, step or hours in this data, so seniority cannot be ruled out. {m['source']}")


def share(value: float | None) -> str:
    return "Hidden" if value is None else f"{value:.0%}"


def marin_view() -> None:
    m = js("marin/marin_attrition.json")
    groups, depts = pq("marin/marin_fairness_groups.parquet"), pq("marin/marin_departments.parquet")
    if not m or groups.empty or depts.empty:
        st.info("Not run yet: `python -m pa marin`.")
        return
    st.subheader("Can we predict who resigns?")
    st.write(
        "Employee records of Marin County, California. The model learned from earlier years and was tested on later ones it had not "
        "seen. Only totals are shown, never a score for a person."
    )
    period = st.selectbox(
        "Period", list(m["periods"]), help="The county's two files use different codings, so each has its own model."
    )
    r = m["periods"][period]
    a = r["attrition"]
    chosen = a["models"][a["chosen_model"]]
    tested = a["test_snapshots"]
    span = f"year-end {tested[0]}" if len(tested) == 1 else f"year-ends {tested[0]}–{tested[-1]}"
    st.caption(f"Predicts a {m['label']}. Tested on {span}: {a['test_exits']} exits in {a['test_rows']:,} records.")
    for col, (label, value, note) in zip(
        st.columns(4),
        [
            ("Actual exit rate", f"{a['test_prevalence']:.1%}", "Share who resigned within 12 months, test period."),
            (
                "Exits caught in top 10%",
                share(chosen["recall_at_capacity"]),
                "Share of leavers in the 10% ranked most at risk.",
            ),
            ("Flags that were right", share(chosen["precision_at_capacity"]), "Share of that 10% who did resign."),
            ("Predicted ÷ actual exits", f"{a['calibration_ratio']:.2f}×", "1.00× is perfect; above 1 over-predicts."),
        ],
        strict=True,
    ):
        col.metric(label, value, help=note)
    if a["test_exits"] < 100:
        st.warning(f"Only {a['test_exits']} exits in this test period: treat these results as indicative.")
    st.subheader("Does the model beat guessing?")
    perf = pd.DataFrame(
        [
            {"model": MODEL_LABELS[k], "value": a["models"][k]["pr_auc"], "lo": lo, "hi": hi}
            for k, (lo, hi) in a["pr_auc_ci"].items()
        ]
    )
    guess = a["models"]["base_rate"]["pr_auc"]
    st.altair_chart(
        interval_chart(perf, "model", "PR-AUC, higher is better (dashed: guessing)", list(MODEL_LABELS.values()), ".3f", guess)
    )
    st.caption(f"Chosen: {MODEL_LABELS[a['chosen_model']]}. Rule: {m['selection_rule']}.")
    st.subheader("Exit rates by year-end")
    st.dataframe(
        pd.DataFrame(r["exit_rates_by_year_end"]).astype({"year_end": str}),
        hide_index=True,
        column_config={
            "year_end": "Year-end",
            "employees": "Employees",
            "voluntary_rate_pct": "Resigned within 12 months, %",
            "retirement_rate_pct": "Retired, %",
            "other_rate_pct": "Other exits, %",
        },
    )
    with st.expander("Does it treat groups evenly?"):
        g = groups[(groups["period"] == period) & groups["enough_exits"]].copy()
        g["group_type"] = g["group_type"].map({"gender": "Gender", "age_band": "Age", "ethnicity": "Ethnicity"})
        gap = r["fairness_gaps"]["gender_female_minus_male"]["recall"]
        st.caption(
            (
                f"Women minus men, share of leavers caught: {100 * gap[0]:+.0f} points (95% CI {100 * gap[1]:+.0f} to {100 * gap[2]:+.0f}). "
                if gap
                else "The gap between women and men is hidden because it rests on under 10 people. "
            )
            + "Groups with under 10 exits are not shown, and a blank figure rests on under 10 people."
        )
        shares = ["observed_rate", "mean_predicted", "flag_rate", "recall"]
        g[shares] *= 100
        st.dataframe(
            g[["group_type", "group", "n", "observed_rate", "mean_predicted", "calibration_ratio", "flag_rate", "recall"]],
            hide_index=True,
            column_config={
                "group_type": "Attribute",
                "group": "Group",
                "n": "Records",
                "observed_rate": st.column_config.NumberColumn("Actual exit rate", format="%.1f%%"),
                "mean_predicted": st.column_config.NumberColumn("Predicted rate", format="%.1f%%"),
                "calibration_ratio": st.column_config.NumberColumn("Predicted ÷ actual", format="%.2f"),
                "flag_rate": st.column_config.NumberColumn("Flagged", format="%.1f%%"),
                "recall": st.column_config.NumberColumn("Leavers caught", format="%.1f%%"),
            },
        )
    with st.expander("Expected and actual exits by department"):
        d = depts[(depts["period"] == period) & depts["people"].notna()]
        st.dataframe(
            d.sort_values("expected_exits", ascending=False).drop(columns="period"),
            hide_index=True,
            column_config={
                "department": "Department",
                "people": "People",
                "person_years": "Records",
                "expected_exits": "Expected exits",
                "observed_exits": "Actual exits",
            },
        )
        st.caption('"None" means fewer than 10 actual exits: the count is hidden to protect individuals.')
    st.caption(m["source"])


OUTLOOK_METHODS = {
    "county_rate": "Same rate for every department",
    "own_past_rate": "The department's own past year",
    "blend": "A blend of the two",
}


def fulton_view() -> None:
    s = js("fulton/fulton_summary.json")
    months, reasons, depts = (pq(f"fulton/fulton_{n}.parquet") for n in ("months", "exits_by_reason", "departments"))
    if not s or months.empty or reasons.empty or depts.empty:
        st.info("Not run yet: `python -m pa fulton`.")
        return
    now, year, refill = s["latest"], s["last_12_months"], s["refill"]
    st.caption(
        f"Fulton County, Georgia: permanent, regular-salary posts from {s['weekly_reports']} weekly reports, "
        f"{s['first_report']} to {s['last_report']}. Exits cover the 12 months to {year['to']}."
    )
    for col, (label, value, note) in zip(
        st.columns(4),
        [
            ("Filled posts", f"{now['filled']:,}", "First weekly report of the latest month."),
            ("Vacancy rate", f"{now['vacancy_rate']:.1%}", "Vacant posts as a share of filled and vacant posts."),
            ("Turnover", f"{year['turnover']:.1%}", "Exits for any reason as a share of average filled posts."),
            ("Half refilled within", f"{refill['median_days']} days", "Counted from the day the post became vacant."),
        ],
        strict=True,
    ):
        col.metric(label, value, help=note)
    st.subheader("Vacancy rate")
    st.altair_chart(
        alt.Chart(months)
        .mark_line(color=BLUE, strokeWidth=2, point=alt.OverlayMarkDef(size=60, opacity=0))
        .encode(
            x=alt.X("month:T", title=None),
            y=alt.Y("vacancy_rate:Q", title=None, axis=alt.Axis(format=".0%"), scale=alt.Scale(domainMin=0)),
            tooltip=[
                alt.Tooltip("month:T", format="%B %Y"),
                alt.Tooltip("vacancy_rate:Q", title="vacancy rate", format=".1%"),
                alt.Tooltip("vacant:Q", title="vacant posts", format=","),
            ],
        )
        .properties(height=260),
        width="stretch",
    )
    st.caption("The county published no reports in May and June 2024.")
    st.subheader("Why people leave")
    table = reasons.pivot(index="reason", columns="year", values="annual_rate").reindex(reasons["reason"].drop_duplicates())
    table.columns = [str(c) for c in table.columns]
    st.dataframe(
        table.reset_index(),
        hide_index=True,
        column_config={"reason": "Reason"} | {c: st.column_config.NumberColumn(format="percent") for c in table.columns},
    )
    partial = reasons.loc[reasons["months"] < 12, ["year", "months"]].drop_duplicates()
    st.caption(
        "Exits a year as a share of filled posts. A blank rests on under 10 people or would reveal such a count. "
        + " ".join(f"{r.year} covers {r.months} months, scaled to a year." for r in partial.itertuples())
    )
    st.subheader("Departments")
    st.dataframe(
        depts,
        hide_index=True,
        column_config={
            "department": "Department",
            "filled": "Filled posts",
            "vacant": "Vacant posts",
            "exits_12m": "Exits, 12 months",
            "turnover_12m": st.column_config.NumberColumn("Turnover", format="percent"),
            "vacancy_rate": st.column_config.NumberColumn("Vacancy rate", format="percent"),
            "median_days_to_refill": "Median days to refill",
            "resignation_outlook": "Resignations, next 6 months",
        },
    )
    risk = s["department_risk"]
    st.caption(
        "Departments with under 10 filled posts are not listed. The outlook compares the expected resignation rate with the county's: "
        "lower is under 0.8 times, higher is over 1.2 times. It is given only for departments with 50 or more filled posts."
    )
    st.subheader("Does a department's past predict its resignations?")
    st.dataframe(
        pd.DataFrame(
            {
                "Method": list(OUTLOOK_METHODS.values()),
                "Error score, lower is better": [risk["mean_poisson_deviance"][m] for m in OUTLOOK_METHODS],
                "Average miss, resignations": [risk["mean_absolute_error"][m] for m in OUTLOOK_METHODS],
            }
        ),
        hide_index=True,
    )
    st.caption(f"Tested on {len(risk['half_years'])} separate half-years, each predicted from earlier months only. {s['source']}")


KPI_NAMES = {
    "headcount": "Headcount",
    "hires": "External hires",
    "voluntary_attrition_12m": "Voluntary attrition",
    "regretted_attrition_12m": "Regretted attrition",
    "internal_fill_rate_12m": "Internal fill rate",
    "time_to_fill_days": "Days to fill a job",
    "offer_acceptance_12m": "Offer acceptance",
    "cost_per_hire_eur_12m": "Cost per external hire",
    "engagement": "Engagement (1 to 5)",
    "compa_ratio": "Pay against range midpoint",
}
FEATURES = {
    "compa_ratio": "Pay against range midpoint",
    "tenure_months": "Time in company",
    "months_since_promo": "Time since promotion",
    "manager_changed_6m": "Recent manager change",
    "engagement_score": "Engagement",
    "engagement_age_months": "Age of survey answer",
    "rating": "Performance rating",
    "training_12m": "Training",
    "job_level": "Job level",
    "month_of_year": "Month of the year",
    "job_family": "Job family",
    "country": "Country",
    "business_unit": "Business unit",
    "org_unit": "Team",
    "hire_source": "Hiring source",
}
BANDS = {"high": "🔴 High", "watch": "🟠 Watch", "normal": "⚪ Normal", "suppressed": "Hidden"}
ALERTS = {
    "data_quality": "Data-quality check failed",
    "dq_report_missing": "Data-quality report missing",
    "attrition_rising": "Attrition is rising",
    "engagement_falling": "Engagement is falling",
    "team_attrition_risk": "Team at high attrition risk",
    "pay_gap_5pct": "Pay gap of 5% or more",
    "input_drift": "Input data has changed",
    "model_calibration": "Attrition model is off target",
    "model_ranking": "Attrition model ranks less well",
    "predictions_missed": "Earlier predictions did not hold",
}
TERMS = {
    "low_pay_per_tenth": "Pay below the midpoint, per 10%",
    "stagnation_36m": "Three years without promotion",
    "manager_change_6m": "Recent manager change",
    "engagement_per_sd": "Higher engagement",
    "first_year": "First year in the company",
    "long_tenure_60m": "Five years or more in the company",
    "april": "April",
    "january": "January",
    "source_referral_first_year": "Hired by referral, first year",
    "source_agency_first_year": "Hired through an agency, first year",
}
METHODS = {
    "drift": "Continue the average change",
    "ets_damped": "Exponential smoothing",
    "naive": "Same as last month",
    "seasonal_naive": "Same as a year ago",
}
STAGES = {
    "applications": "Applied",
    "screened": "Screened",
    "interviewed": "Interviewed",
    "offered": "Offer made",
    "hired": "Hired",
}
PERCENT = "%.1f%%"
number, percent = st.column_config.NumberColumn, partial(st.column_config.NumberColumn, format=PERCENT)


def category(name: str) -> str:
    """'Sales|4' as people say it."""
    return str(name).replace("|", ", level ")


def plain(message: str) -> str:
    """An alert's text with model inputs under the names used on this page."""
    for code, name in FEATURES.items():
        if "_" in code:
            message = message.replace(code, name.lower())
    return message


def month_name(year_month: str) -> str:
    return f"{pd.Timestamp(year_month):%B %Y}"


def table(d: pd.DataFrame, columns: dict[str, object]) -> None:
    """Show only the named columns, in this order, under a plain name."""
    shares = [c for c, v in columns.items() if isinstance(v, dict) and v["type_config"].get("format") == PERCENT]
    d = d[list(columns)].assign(**{c: 100 * pd.to_numeric(d[c]) for c in shares})
    st.dataframe(d, width="stretch", hide_index=True, column_config=columns)


TOPICS = {
    "leaders": "Senior leaders",
    "supervisor": "Direct supervisor",
    "use_of_talents": "Use of my talents",
    "accomplishment": "Feeling of accomplishment",
    "skill_development": "Chances to improve skills",
    "workload": "Workload",
    "pay": "Pay",
    "recognition": "Recognition",
    "involvement": "Say in decisions",
    "information": "Information from management",
}
MODEL_NAMES = {"base_rate": "Guessing", "all_features_logistic": "Logistic regression", "lightgbm": "LightGBM"}


def cards(items: list[tuple[str, str, str | None, str]]) -> None:
    """A row of figures: name, value, change, and what it is and where it comes from."""
    for col, (label, value, change, note) in zip(st.columns(len(items)), items, strict=True):
        col.metric(label, value, change, help=note, border=True, height="stretch", delta_color="off")


def bars(d: pd.DataFrame, y: str, x: str, order: list[str] | str, fmt_: str, title: str) -> alt.LayerChart:
    """One bar per row with its value written next to it."""
    base = alt.Chart(d).encode(
        y=alt.Y(f"{y}:N", sort=order, title=None, axis=alt.Axis(labelLimit=260)),
        x=alt.X(f"{x}:Q", title=None, axis=None, scale=alt.Scale(domainMin=0)),
        tooltip=[alt.Tooltip(f"{y}:N", title="group"), alt.Tooltip(f"{x}:Q", title=title, format=fmt_)],
    )
    return (
        base.mark_bar(color=BLUE, cornerRadiusEnd=4, size=20)
        + base.mark_text(align="left", dx=6, color=TEXT).encode(text=alt.Text(f"{x}:Q", format=fmt_))
    ).properties(height=alt.Step(32))


def model_table(m: dict, simple: str) -> None:
    """How a real-data model did on the later period it had never seen."""
    names = MODEL_NAMES | {"simple_logistic": simple}
    perf = pd.DataFrame(m["models"]).T.rename_axis("model").reset_index()
    perf["model"] = [names[x] + (" (used)" if x == m["chosen_model"] else "") for x in perf["model"]]
    table(
        perf,
        {
            "model": "Model",
            "pr_auc": number("PR-AUC", format="%.3f"),
            "roc_auc": number("ROC-AUC", format="%.3f"),
            "brier": number("Brier score", format="%.3f"),
            "recall_at_capacity": percent("Found in top 10%"),
            "precision_at_capacity": percent("Right in top 10%"),
        },
    )
    lo, hi = m["chosen_minus_simple_pr_auc_ci"]
    st.caption(
        f"Tested on {m['test_rows']:,} later records. Gain in PR-AUC over the simple model: {lo:+.3f} to {hi:+.3f} (95% range). "
        f"Predicted ÷ actual: {m['calibration_ratio']:.2f}. Rule: {m['selection_rule']}."
    )


def survey_view() -> None:
    s = js("fevs/fevs_summary.json")
    topics, agencies, groups = (pq(f"fevs/fevs_{n}.parquet") for n in ("drivers", "agencies", "segments"))
    if not s or topics.empty or agencies.empty or groups.empty:
        st.info("Not run yet: `python -m pa fevs`.")
        return
    year = s["latest_year"]
    now, before = s["overall"][str(year)], s["overall"][str(year - 1)]
    st.caption(
        f"US Federal Employee Viewpoint Survey, {year}: {now['answers']:,} anonymous answers, weighted to the whole workforce."
    )

    def points(k: str) -> str:
        return f"{now[k] - before[k]:+.1f} pts on {year - 1}"

    cards(
        [
            (
                "Engagement",
                f"{now['engagement']:.0f}%",
                points("engagement"),
                "Average share of positive answers to 15 questions.",
            ),
            (
                "Satisfaction",
                f"{now['satisfaction']:.0f}%",
                points("satisfaction"),
                "Job, pay, organisation, would recommend it.",
            ),
            (
                "Looking for another job",
                f"{now['another_job']:.0f}%",
                points("another_job"),
                "Considering leaving within a year for another job, in or outside government. Saying so is not the same as leaving.",
            ),
        ]
    )
    st.subheader("What goes with looking for another job?")
    long = topics.assign(topic=topics["topic"].map(TOPICS)).melt(
        "topic", ["looking_if_bad", "looking_if_good"], var_name="who", value_name="share"
    )
    long["who"] = long["who"].map({"looking_if_bad": "Rated low", "looking_if_good": "Rated high"})
    order = [TOPICS[t] for t in topics["topic"]]
    base = alt.Chart(long).encode(y=alt.Y("topic:N", sort=order, title=None, axis=alt.Axis(labelLimit=260)))
    line = base.mark_line(color="#4b5563", strokeWidth=2).encode(x="share:Q", detail="topic:N")
    dots = base.mark_circle(size=110, opacity=1).encode(
        x=alt.X(
            "share:Q",
            title="looking for another job, %",
            scale=alt.Scale(domain=[0, 60]),
            axis=alt.Axis(tickCount=6),
        ),
        color=alt.Color(
            "who:N",
            scale=alt.Scale(domain=["Rated low", "Rated high"], range=[BLUE, GREY]),
            legend=alt.Legend(title=None, orient="top"),
        ),
        tooltip=[
            alt.Tooltip("topic:N"),
            alt.Tooltip("who:N", title="topic is"),
            alt.Tooltip("share:Q", title="looking, %", format=".1f"),
        ],
    )
    st.altair_chart((line + dots).properties(height=alt.Step(30)), width="stretch")
    top = topics.iloc[0]
    st.caption(
        f"{top['looking_if_bad']:.0f}% of people who judge their {TOPICS[top['topic']].lower()} badly are looking, against "
        f"{top['looking_if_good']:.0f}% of those who judge them well. The answers go together; that does not prove one causes the other."
    )
    st.subheader("Can the answers show who is looking?")
    m = s["model"]
    best = m["models"][m["chosen_model"]]
    st.write(
        f"Trained on the {m['trained_on']} survey and tested on the {m['tested_on']} survey. Of the 10% ranked highest, "
        f"**{best['precision_at_capacity']:.0%} were looking for another job**, against {m['test_prevalence']:.0%} of everyone who answered (before weighting)."
    )
    with st.expander("For analysts: how the model was tested"):
        model_table(m, "Time in government only")
        st.caption(
            "Opinions and the question about leaving come from the same questionnaire, so this describes who is looking now. "
            "It is not a forecast of who will leave. Some people may have answered in both years."
        )
        fair = pq("fevs/fevs_fairness.parquet")
        if not fair.empty:
            st.markdown("**Does it treat groups evenly?**")
            table(
                fair.assign(group_type=fair["group_type"].str.capitalize()),
                {
                    "group_type": "Attribute",
                    "group": "Group",
                    "n": number("Answers", format="localized"),
                    "observed_rate": percent("Looking"),
                    "mean_predicted": percent("Predicted"),
                    "calibration_ratio": number("Predicted ÷ actual", format="%.2f"),
                    "flag_rate": percent("In top 10%"),
                },
            )
            st.caption("The model never sees gender, age or race. People who did not state them are left out of this table.")
    st.subheader("Agencies and groups")
    columns = {
        "answers": number("Answers", format="localized"),
        "engagement": number("Engagement, %", format="%.0f"),
        "satisfaction": number("Satisfaction, %", format="%.0f"),
        "another_job": number("Looking for another job, %", format="%.0f"),
    }
    names = {"agency": "Agency", "tenure": "Time in government", "role": "Role", "age": "Age", "gender": "Gender", "race": "Race"}
    dim = st.selectbox("Compare by", list(names), format_func=names.get)
    if dim == "agency":
        change = {"engagement_change": number(f"Engagement on {year - 1}, points", format="%+.1f")}
        table(agencies, {"agency": "Agency"} | columns | change)
    else:
        table(groups[groups["dimension"] == dim], {"group": names[dim]} | columns)
    st.caption(s["source"])


BAND_ORDER = ["None", "1 to 4", "5 to 9", "10 to 24", "25 to 49", "50 to 99", "100 to 249", "250 or more"]


def jobs_view() -> None:
    s, groups, quarters = (
        js("usajobs/usajobs_summary.json"),
        pq("usajobs/usajobs_groups.parquet"),
        pq("usajobs/usajobs_quarters.parquet"),
    )
    if not s or groups.empty or quarters.empty:
        st.info("Not run yet: `python -m pa usajobs`.")
        return
    y = s["last_settled_year"]
    st.caption(
        f"US federal job announcements that closed {pd.Timestamp(y['from']):%B %Y} to {pd.Timestamp(y['to']):%B %Y}, "
        "the latest year with outcomes. The source ends in December 2023."
    )
    cards(
        [
            ("Job announcements", f"{y['announcements']:,}", None, "Closed in this year, in the 24 largest agencies."),
            ("Typical applications", f"{y['median_applications']:.0f}", None, "Median per announcement."),
            ("Someone selected", f"{y['selection_rate']:.0%}", None, "Announcements with at least one selection recorded."),
            ("Typical days open", f"{y['median_days_open']:.0f}", None, "Median, first to last day for applications."),
        ]
    )
    st.subheader("Do more applications help?")
    bands = groups[groups["dimension"] == "band"].assign(pct=lambda d: d["selection_rate"])
    st.altair_chart(bars(bands, "group", "pct", BAND_ORDER, ".0%", "someone selected"), width="stretch")
    st.caption(
        "Share of announcements with a selection, by number of applications. A job can be filled through a second announcement, "
        "so no selection does not always mean the job stayed empty."
    )
    st.subheader("Over time")
    names = {
        "selection_rate": "Someone selected",
        "median_applications": "Typical applications",
        "announcements": "Job announcements",
    }
    k = st.selectbox("Figure", list(names), format_func=names.get)
    axis = ".0%" if k == "selection_rate" else ",.0f"
    st.altair_chart(
        alt.Chart(quarters.dropna(subset=[k]))
        .mark_line(color=BLUE, strokeWidth=2, point=alt.OverlayMarkDef(size=60, color=BLUE))
        .encode(
            x=alt.X("quarter:T", title=None, axis=alt.Axis(format="%b %Y", tickCount=6, grid=False)),
            y=alt.Y(f"{k}:Q", title=None, scale=alt.Scale(zero=False), axis=alt.Axis(format=axis, tickCount=5)),
            tooltip=[
                alt.Tooltip("quarter:T", title="quarter from", format="%B %Y"),
                alt.Tooltip(f"{k}:Q", title=names[k], format=axis),
            ],
        )
        .properties(height=260),
        width="stretch",
    )
    st.caption("By closing quarter. Outcomes are shown once an announcement has been closed for six months.")
    st.subheader("Agencies and occupations")
    kinds = {
        "agency": "Agency",
        "occupation": "Occupation",
        "open_to": "Who may apply",
        "assessment": "How candidates are assessed",
    }
    dim = st.selectbox("Split by", list(kinds), format_func=kinds.get)
    table(
        groups[groups["dimension"] == dim].sort_values("announcements", ascending=False),
        {
            "group": kinds[dim],
            "announcements": number("Announcements", format="localized"),
            "median_applications": number("Typical applications", format="%.0f"),
            "median_days_open": number("Typical days open", format="%.0f"),
            "selection_rate": percent("Someone selected"),
        },
    )
    m = s["model"]
    best = m["models"][m["chosen_model"]]
    st.subheader("Can we tell which announcements will fail?")
    low = m["calibration_by_decile"][0]
    st.write(
        f"Trained on announcements up to {pd.Timestamp(m['train_closed'][1]):%B %Y} and tested on the year after. Of the 10% ranked "
        f"least likely to succeed, **{1 - low['observed']:.0%} ended with nobody selected**, against {1 - m['test_prevalence']:.0%} of all. Announcements without any application are left out."
    )
    with st.expander("For analysts: how the model was tested"):
        model_table(m, "Number of applications only")
        st.caption(f"Uses only what is known on the closing date. ROC-AUC {best['roc_auc']:.2f}: useful, far from certain.")
    st.caption(s["source"])


def overview() -> None:
    kpi, survey, jobs = pq("opm/opm_kpis.parquet"), js("fevs/fevs_summary.json"), js("usajobs/usajobs_summary.json")
    county, pay, posts = js("marin/marin_attrition.json"), js("mcg/mcg_pay_equity.json"), js("fulton/fulton_summary.json")
    if kpi.empty or not all((survey, jobs, county, pay, posts)):
        st.info("Some sources are not loaded yet. Each tab says which command to run.")
        return
    last = kpi["month"].max()
    federal = kpi[(kpi["unit"] == "All") & (kpi["month"] == last)].set_index("kpi")["value"]
    answers, year = survey["overall"][str(survey["latest_year"])], jobs["last_settled_year"]
    st.subheader("US federal workforce at a glance")
    when = f"{last:%B %Y}, U.S. Office of Personnel Management."
    cards(
        [
            ("Employees", f"{federal['headcount'] / 1e6:.2f} million", f"{federal['net_change_12m']:+,.0f} in a year", when),
            ("Quit in 12 months", f"{federal['quit_rate_12m']:.1%}", None, f"Quits over average headcount. {when}"),
            ("Left for any reason", f"{federal['separation_rate_12m']:.1%}", None, f"Except transfers between agencies. {when}"),
        ]
    )
    when = f"Federal Employee Viewpoint Survey {survey['latest_year']}."
    cards(
        [
            ("Engagement", f"{answers['engagement']:.0f}%", None, f"Average share of positive answers. {when}"),
            ("Looking for another job", f"{answers['another_job']:.0f}%", None, f"Within a year. {when}"),
            (
                "Job ads with someone selected",
                f"{year['selection_rate']:.0%}",
                None,
                f"Closed in the year to {year['to']}. GSA hiring data.",
            ),
        ]
    )
    st.caption("Each figure is from a different date: hover over the question mark for its date and source.")
    st.subheader("What the data shows")
    topics = pq("fevs/fevs_drivers.parquet")
    top = topics.iloc[0]
    now = pay["pooled_by_year"][str(pay["latest_year"])]
    a = county["periods"]["2013-2020"]["attrition"]
    lines = [
        f"**Leadership goes with staying.** {top['looking_if_bad']:.0f}% of federal employees who judge {TOPICS[top['topic']].lower()} "
        f"badly are looking for another job, against {top['looking_if_good']:.0f}% of those who judge them well. *(Engagement)*",
        f"**Almost half of federal job ads end with nobody selected** ({1 - year['selection_rate']:.0%}), and ads with few applications "
        "fail most often. *(Hiring)*",
        f"**Empty posts stay empty for months.** At Fulton County half are refilled within {posts['refill']['median_days']} days. *(Hiring)*",
        f"**A small pay gap that is not conclusive.** At Montgomery County women earn {now['adjusted_gap_pct']:.1f}% less in the same grade "
        "and department, but the gap disappears when people are compared within a division. *(Pay equity)*",
        f"**Resignations are hard to predict from basic records.** At Marin County the model scores {a['models'][a['chosen_model']]['pr_auc']:.3f} "
        f"against {a['models']['base_rate']['pr_auc']:.3f} for guessing, no clear gain over length of service alone. *(Attrition)*",
    ]
    st.markdown("\n".join(f"- {x}" for x in lines))


def sources_view() -> None:
    survey, jobs, county = js("fevs/fevs_summary.json"), js("usajobs/usajobs_summary.json"), js("marin/marin_attrition.json")
    st.subheader("Where the data comes from")
    st.dataframe(
        pd.DataFrame(
            [
                (
                    "Workforce",
                    "U.S. Office of Personnel Management",
                    "About 2 million employees, monthly",
                    "https://data.opm.gov",
                ),
                (
                    "Engagement",
                    "OPM Federal Employee Viewpoint Survey",
                    "1.3 million answers, 2023 and 2024",
                    "https://www.opm.gov/fevs/public-data-file/",
                ),
                (
                    "Hiring",
                    "General Services Administration",
                    "1.1 million job announcements, 2019 to 2023",
                    "https://catalog.data.gov/dataset/federal-hiring-assessments-and-selection-outcome-dataset",
                ),
                (
                    "Vacancies",
                    "Fulton County, Georgia",
                    "About 4,200 filled posts, weekly",
                    "https://sharefulton.fultoncountyga.gov",
                ),
                ("Attrition", "Marin County, California", "Employee records, 2013 to 2026", "https://data.marincounty.gov"),
                (
                    "Pay equity",
                    "Montgomery County, Maryland",
                    "About 10,000 employees a year",
                    "https://data.montgomerycountymd.gov",
                ),
            ],
            columns=["Topic", "Published by", "Covers", "Link"],
        ),
        hide_index=True,
        width="stretch",
        column_config={"Link": st.column_config.LinkColumn(display_text="Open")},
    )
    st.caption(
        "These are different employers and dates, so figures are never combined across sources. To protect people, only totals are "
        "shown, and groups under 10 and counts of 1 to 9 are hidden."
    )
    if survey:
        st.subheader("Do the figures match the official ones?")
        rows = [
            {"figure": f"{k.rsplit('_', 1)[0].capitalize()} {k.rsplit('_', 1)[1]}", **v} for k, v in survey["against_opm"].items()
        ]
        table(
            pd.DataFrame(rows),
            {
                "figure": "Survey score",
                "opm": number("Published by OPM, %", format="%.0f"),
                "this_project": number("This project, %", format="%.1f"),
            },
        )
    if survey and jobs and county:
        st.subheader("Models trained and tested on real data")
        a = county["periods"]["2013-2020"]["attrition"]
        s, j = survey["model"], jobs["model"]
        rows = [
            ("Looking for another job", f"{s['trained_on']} survey", f"{s['tested_on']} survey", s),
            ("Job ad ends in a selection", f"Closed to {j['train_closed'][1]}", f"Closed to {j['test_closed'][1]}", j),
            (
                "Resigns within a year (Marin)",
                f"Year-ends {a['train_snapshots'][0]}–{a['train_snapshots'][-1]}",
                f"Year-ends {a['test_snapshots'][0]}–{a['test_snapshots'][-1]}",
                a,
            ),
        ]
        table(
            pd.DataFrame(
                [
                    {
                        "what": what,
                        "train": train,
                        "test": test,
                        "guess": m["models"]["base_rate"]["pr_auc"],
                        "model": m["models"][m["chosen_model"]]["pr_auc"],
                        "ratio": m["calibration_ratio"],
                    }
                    for what, train, test, m in rows
                ]
            ),
            {
                "what": "Predicts",
                "train": "Trained on",
                "test": "Tested on",
                "guess": number("Guessing, PR-AUC", format="%.2f"),
                "model": number("Model, PR-AUC", format="%.2f"),
                "ratio": number("Predicted ÷ actual", format="%.2f"),
            },
        )
        st.caption(
            "Each model is tested on a later period than it was trained on. Compare a score with guessing in the same row only."
        )


def demo_view() -> None:
    kpis = pq("kpi_unit_month.parquet")
    if kpis.empty:
        st.info("Not run yet: `python -m pa run`.")
        return

    cat = catalogue()
    dq = js("dq_report.json")
    units = ["All"] + sorted(u for u in kpis["business_unit"].unique() if u != "All")
    as_of = f"{pd.Timestamp(kpis['month'].max()):%B %Y}"
    st.info(
        "**Simulated company.** This tab shows the monthly product on made-up records, because no employer publishes pay, managers, "
        "engagement, hiring and exits for the same people. Every other tab uses real public records."
    )
    if dq and not dq.get("passed"):
        st.error("The latest run failed its data-quality checks. The figures below are from an earlier run.")
    unit = st.selectbox("Business unit", units, format_func=lambda u: "Whole company" if u == "All" else u)
    unit_name = "Whole company" if unit == "All" else unit
    st.caption(
        f"{as_of}. The choice above applies to KPIs, Attrition and Workforce plan. A dash or blank is a hidden small group, not zero."
    )
    tabs = st.tabs(["KPIs", "Attrition", "Hiring", "Pay equity", "Workforce plan", "Checks"])

    with tabs[0]:
        lat = latest(kpis)
        row = lat[lat["business_unit"] == unit].set_index("kpi")
        shown = [
            "headcount",
            "voluntary_attrition_12m",
            "regretted_attrition_12m",
            "engagement",
            "time_to_fill_days",
            "offer_acceptance_12m",
            "internal_fill_rate_12m",
            "cost_per_hire_eur_12m",
        ]
        for start in (0, 4):
            for col, k in zip(st.columns(4), shown[start : start + 4], strict=True):
                spec = cat[k]
                col.metric(
                    KPI_NAMES[k],
                    fmt(row["value"].get(k), spec["unit"]),
                    delta(row["change"].get(k), spec["unit"]),
                    delta_color={"lower": "inverse", "higher": "normal"}.get(spec["better"], "off"),
                    help=f"{spec['label']}. {spec['definition']}",
                    border=True,
                )
        st.caption(
            "Arrows compare with a year ago: green is better, red is worse. Hover over the question mark for a definition."
        )

        alerts = js("alerts.json") or []
        mine = [a for a in alerts if unit == "All" or a["scope"] == unit or str(a["scope"]).startswith(unit + " - ")]
        mine.sort(key=lambda a: a["severity"] != "high")
        st.subheader("Needs attention")
        high = sum(a["severity"] == "high" for a in mine)
        if mine:
            st.caption(f"{high} high and {len(mine) - high} medium. Open a line to see who and why.")
        else:
            st.caption("Nothing this month.")
        for rule in dict.fromkeys(a["rule"] for a in mine):
            same = [a for a in mine if a["rule"] == rule]
            icon = "🔴 High" if same[0]["severity"] == "high" else "🟠 Medium"
            with st.expander(f"{icon} · **{ALERTS.get(rule, rule.replace('_', ' '))}** · {len(same)}"):
                for text in dict.fromkeys(plain(a["message"]) for a in same):  # the same text once, for everyone it is about
                    who = "; ".join(FEATURES.get(a["scope"], category(a["scope"])) for a in same if plain(a["message"]) == text)
                    st.markdown(f"**{who}**  \n{text}")

        st.subheader("Trend")
        k = st.selectbox("Show", list(cat), format_func=KPI_NAMES.get, index=list(cat).index("voluntary_attrition_12m"))
        axis = {"rate": ".1%", "eur": ",.0f", "people": ",.0f", "days": ".0f"}.get(cat[k]["unit"], ".2f")
        trend = kpis[(kpis["kpi"] == k) & (kpis["business_unit"].isin(["All", unit]))].dropna(subset=["value"])
        if cat[k]["unit"] == "people":  # a unit next to the whole company would be a flat line
            trend = trend[trend["business_unit"] == unit]
        trend = trend.assign(who=trend["business_unit"].replace("All", "Whole company"))
        names = [unit_name] + (["Whole company"] if trend["who"].nunique() > 1 else [])
        st.altair_chart(
            alt.Chart(trend)
            .mark_line(strokeWidth=2, point=alt.OverlayMarkDef(size=60, opacity=0))
            .encode(
                x=alt.X("month:T", title=None, axis=alt.Axis(format="%b %Y", tickCount=6, grid=False)),
                y=alt.Y("value:Q", title=None, scale=alt.Scale(zero=False), axis=alt.Axis(format=axis, tickCount=5)),
                color=alt.Color(
                    "who:N",
                    scale=alt.Scale(domain=names, range=[BLUE, GREY][: len(names)]),
                    legend=alt.Legend(title=None, orient="top", symbolType="stroke", symbolStrokeWidth=2)
                    if len(names) > 1
                    else None,
                ),
                tooltip=[
                    alt.Tooltip("who:N", title="unit"),
                    alt.Tooltip("month:T", format="%B %Y"),
                    alt.Tooltip("value:Q", title=KPI_NAMES[k], format=axis),
                ],
            )
            .properties(height=280),
            width="stretch",
        )
        st.caption(cat[k]["definition"])

    with tabs[1]:
        risk = pq("attrition_team_risk.parquet")
        m = js("attrition_metrics.json")
        st.subheader("Which teams may lose more people?")
        st.caption("Expected resignations in the next six months, by team. No individual is scored or shown.")
        if not risk.empty:
            view = risk if unit == "All" else risk[risk["business_unit"] == unit]
            view = view.assign(
                band=view["band"].map(BANDS),
                top_drivers=view["top_drivers"].map(
                    lambda x: ", ".join(FEATURES.get(f, f) for f in x.split(", ")) if x else None
                ),
            )
            table(
                view,
                {
                    "org_unit": "Team",
                    "band": "Risk",
                    "headcount": "People",
                    "expected_exits_6m": number("Expected exits", format="%.0f"),
                    "expected_rate_6m": percent("Share of team"),
                    "top_drivers": st.column_config.TextColumn("Main reasons", width="large"),
                },
            )
            st.caption(
                "High: at least 1.25 times the company's rate. Watch: at least 1.10 times. Use it to start a conversation, not to decide."
            )
        tv = m.get("team_validation") if m else None
        if tv and tv["high_over_normal"]:
            b = tv["bands"]
            lo, hi = tv["high_over_normal_ci"] or (None, None)
            st.info(
                f"**Did this work in the past?** Teams marked high lost {b['high']['observed_rate']:.1%} of their people in six months "
                f"(predicted {b['high']['expected_rate']:.1%}), normal teams {b['normal']['observed_rate']:.1%}: "
                f"{tv['high_over_normal']:.2f} times the rate"
                + (f" (95% range {lo:.2f} to {hi:.2f})." if lo is not None else ".")
            )
        imp = pq("attrition_importance.parquet")
        if not imp.empty:
            st.subheader("What matters most to the model?")
            imp = imp.assign(name=imp["feature"].map(FEATURES)).head(8)
            st.altair_chart(
                alt.Chart(imp)
                .mark_bar(color=BLUE, cornerRadiusEnd=4, size=18)
                .encode(
                    x=alt.X(
                        "mean_abs_contribution:Q", title="influence on the prediction", axis=alt.Axis(labels=False, grid=False)
                    ),
                    y=alt.Y("name:N", sort="-x", title=None, axis=alt.Axis(labelLimit=220)),
                    tooltip=[
                        alt.Tooltip("name:N", title="input"),
                        alt.Tooltip("mean_abs_contribution:Q", title="mean |contribution|", format=".3f"),
                    ],
                )
                .properties(height=alt.Step(30)),
                width="stretch",
            )
            st.caption("The eight strongest of 15 inputs. Influence is not proof of a cause.")
        if m:
            with st.expander("For analysts: how the model was tested"):
                st.write(f"Used: **{MODEL_LABELS[m['chosen_model']]}**. Rule: {m['selection_rule']}.")
                perf = pd.DataFrame(m["models"]).T.rename_axis("model").reset_index()
                perf["model"] = perf["model"].map({"base_rate": "Guessing", **MODEL_LABELS})
                table(
                    perf,
                    {
                        "model": "Model",
                        "pr_auc": number("PR-AUC", format="%.3f"),
                        "roc_auc": number("ROC-AUC", format="%.3f"),
                        "brier": number("Brier score", format="%.3f"),
                        "recall_at_capacity": percent("Leavers in top 10%"),
                        "precision_at_capacity": percent("Top 10% who left"),
                    },
                )
                lo, hi = m["lightgbm_minus_logistic_pr_auc_ci"]
                st.caption(
                    f"LightGBM minus logistic PR-AUC, 95% CI: {lo:+.3f} to {hi:+.3f}. {m['test_prevalence']:.1%} left in the test period."
                )

    with tabs[2]:
        funnel = pq("funnel_by_source.parquet")
        quality = pq("source_quality.parquet")
        st.caption("Whole company. These figures describe the hiring process, not any candidate.")
        if not funnel.empty:
            st.subheader("From application to hire")
            left, right = st.columns(2)
            year = left.selectbox("Year", sorted(funnel["year"].unique(), reverse=True))
            source = right.selectbox("Hiring source", sorted(funnel["source"].unique()))
            this_year = funnel[funnel["year"] == year]
            steps = this_year[this_year["source"] == source].melt(value_vars=list(STAGES), var_name="stage", value_name="n")
            steps["stage"] = steps["stage"].map(STAGES)
            bars = (
                alt.Chart(steps)
                .mark_bar(color=BLUE, cornerRadiusEnd=4, size=24)
                .encode(
                    y=alt.Y("stage:N", sort=list(STAGES.values()), title=None),
                    x=alt.X("n:Q", title=None, axis=None),
                    tooltip=[alt.Tooltip("stage:N"), alt.Tooltip("n:Q", title="people", format=",.0f")],
                )
            )
            labels = bars.mark_text(align="left", dx=6, color=TEXT).encode(text=alt.Text("n:Q", format=",.0f"))
            st.altair_chart((bars + labels).properties(height=alt.Step(36)), width="stretch")
            st.markdown(f"**Compare sources, {year}**")
            table(
                this_year.sort_values("application_to_hire", ascending=False),
                {
                    "source": "Hiring source",
                    "applications": number("Applied", format="localized"),
                    "hired": number("Hired", format="localized"),
                    "application_to_hire": percent("Applicants hired"),
                    "offer_acceptance": percent("Offers accepted"),
                },
            )
        if not quality.empty:
            st.subheader("Do hires stay?")
            km = pq("retention_by_source.parquet")
            both = (
                quality
                if km.empty
                else quality.merge(km.drop(columns="hires"), left_on="source", right_on="hire_source", how="left")
            )
            columns = {
                "source": "Hiring source",
                "hires": number("Hires", format="localized"),
                "retention_90d": percent("Still here after 90 days"),
                "retention_1y": percent("Still here after 1 year"),
            }
            if not km.empty:
                columns["retained_24m"] = percent("Not resigned after 2 years")
            table(both, columns | {"avg_first_rating": number("First rating", format="%.2f")})
            if not km.empty:
                st.caption(
                    "The first two columns count everyone who left for any reason. The two-year column counts resignations only and is an "
                    "estimate (Kaplan-Meier), so it can be the higher one."
                )

    with tabs[3]:
        pay = pq("pay_equity.parquet")
        st.subheader("Are women and men paid the same for the same job?")
        if not pay.empty:
            p = pay[pay["status"] != "suppressed"].assign(name=lambda d: d["category"].map(category))
            flagged = p[p["status"] == "flag"]
            st.write(
                f"In **{len(flagged)} of {len(p)}** job groups women are paid at least 5% less than comparable men"
                + (f": {'; '.join(sorted(flagged['name']))}." if len(flagged) else ".")
            )
            st.caption(
                "Compared within one job group, for the same country, tenure and rating. From 5%, EU pay-transparency rules call for a "
                "joint pay assessment unless the gap is justified."
            )
            base = alt.Chart(p).encode(
                y=alt.Y("name:N", sort=alt.EncodingSortField("adjusted_gap_pct", order="descending"), title=None),
                tooltip=[
                    alt.Tooltip("name:N", title="job group"),
                    alt.Tooltip("adjusted_gap_pct:Q", title="gap, %", format=".1f"),
                    alt.Tooltip("adjusted_ci_low_pct:Q", title="95% low", format=".1f"),
                    alt.Tooltip("adjusted_ci_high_pct:Q", title="95% high", format=".1f"),
                ],
            )
            paint = alt.condition("datum.status == 'flag'", alt.value(RED), alt.value(BLUE))
            ci = base.mark_rule(strokeWidth=2).encode(
                x=alt.X("adjusted_ci_low_pct:Q", title="women paid less, % (dashed: 5% limit)"),
                x2="adjusted_ci_high_pct:Q",
                color=paint,
            )
            dot = base.mark_circle(size=80, opacity=1).encode(x="adjusted_gap_pct:Q", color=paint)
            limit = alt.Chart(pd.DataFrame({"x": [5]})).mark_rule(strokeDash=[4, 4], color="#8a8a8a").encode(x="x:Q")
            st.altair_chart((limit + ci + dot).properties(height=alt.Step(20)), width="stretch")
            st.caption("Dot: best estimate. Line: 95% range. Red: 5% or more. Below zero, women are paid more.")
            with st.expander("All job groups as a table"):
                table(
                    pay.assign(
                        category=pay["category"].map(category),
                        status=pay["status"]
                        .map({"flag": "🔴 5% or more", "ok": "Under 5%", "suppressed": "Hidden"})
                        .fillna(pay["status"]),
                    ).sort_values("adjusted_gap_pct", ascending=False),
                    {
                        "category": "Job group",
                        "status": "Result",
                        "adjusted_gap_pct": number("Gap, like for like, %", format="%.1f"),
                        "adjusted_ci_low_pct": number("95% low", format="%.1f"),
                        "adjusted_ci_high_pct": number("95% high", format="%.1f"),
                        "raw_gap_pct": number("Simple average gap, %", format="%.1f"),
                        "n_female": "Women",
                        "n_male": "Men",
                    },
                )

    with tabs[4]:
        hist = pq("headcount_history.parquet")
        fc = pq("headcount_forecast.parquet")
        f = js("forecast.json")
        if not hist.empty and not fc.empty and f:
            if unit == "All":
                hist = hist.groupby("month", as_index=False)["headcount"].sum()
                fc = pd.DataFrame(f["company"]).assign(month=lambda d: pd.to_datetime(d["month"]))
            else:
                hist, fc = hist[hist["business_unit"] == unit], fc[fc["business_unit"] == unit]
            now, end = hist.sort_values("month").iloc[-1], fc.sort_values("month").iloc[-1]
            st.subheader("How many people will we have?")
            cards = st.columns(3)
            cards[0].metric(f"Now ({now['month']:%b %Y})", f"{now['headcount']:,.0f}", border=True, height="stretch")
            cards[1].metric(
                f"Expected ({end['month']:%b %Y})",
                f"{end['forecast_headcount']:,.0f}",
                f"{end['forecast_headcount'] - now['headcount']:+,.0f}",
                delta_color="off",
                border=True,
                height="stretch",
            )
            cards[2].metric(
                "Likely range", f"{end['forecast_low']:,.0f} to {end['forecast_high']:,.0f}", border=True, height="stretch"
            )
            both = pd.concat(
                [
                    hist.assign(kind="Actual")[["month", "headcount", "kind"]],
                    # the forecast line starts at the last actual month, so the two join up
                    pd.DataFrame([{"month": now["month"], "headcount": now["headcount"], "kind": "Forecast"}]),
                    fc.rename(columns={"forecast_headcount": "headcount"}).assign(kind="Forecast")[
                        ["month", "headcount", "kind"]
                    ],
                ]
            )
            lines = (
                alt.Chart(both)
                .mark_line(color=BLUE, strokeWidth=2, point=alt.OverlayMarkDef(size=60, opacity=0))
                .encode(
                    x=alt.X("month:T", title=None, axis=alt.Axis(format="%b %Y", tickCount=6, grid=False)),
                    y=alt.Y("headcount:Q", title=None, scale=alt.Scale(zero=False), axis=alt.Axis(format=",.0f", tickCount=5)),
                    strokeDash=alt.StrokeDash(
                        "kind:N", legend=alt.Legend(title=None, orient="top", symbolType="stroke", symbolStrokeWidth=2)
                    ),
                    tooltip=["kind:N", alt.Tooltip("month:T", format="%B %Y"), alt.Tooltip("headcount:Q", format=",.0f")],
                )
            )
            band = (
                alt.Chart(fc)
                .mark_area(opacity=0.2, color=BLUE)
                .encode(x="month:T", y=alt.Y("forecast_low:Q", title=None), y2="forecast_high:Q")
            )
            st.altair_chart((band + lines).properties(height=320), width="stretch")
            rng = f["intervals"]
            st.caption(
                f"The shaded range should hold {rng['level']:.0%} of the time. In past tests it held for {rng['coverage']:.0%} of unit "
                f"figures and {rng['company_coverage']:.0%} of company figures. The simulated company refills every exit, so its total hardly varies: "
                "expect a much wider range at a real employer."
            )
            with st.expander("For analysts: forecast methods compared"):
                used, test = METHODS[f["published_model"]], f["selection"]
                lo, hi = test["mase_minus_naive_ci"]
                st.write(
                    f"Used: **{used}**. Rule: assume no change unless another method is clearly better. The best other one, "
                    f"{METHODS[test['compared']]}, differed by {test['mase_minus_naive']:+.2f} in average error (95% range {lo:+.2f} to {hi:+.2f})."
                )
                errors = pd.DataFrame({"mean": f["mean_mase"], "median": f["median_mase"]}).rename_axis("method").reset_index()
                table(
                    errors.assign(method=errors["method"].map(METHODS)).sort_values("mean"),
                    {
                        "method": "Method",
                        "mean": number("Average error (MASE)", format="%.2f"),
                        "median": number("Median error (MASE)", format="%.2f"),
                    },
                )
                st.caption(
                    "Each method forecast past months from earlier data only. Lower is better; 1.0 is the error of assuming no change from one month to the next."
                )

    with tabs[5]:
        watch = js("monitoring.json")
        st.subheader("Health check")
        cards = st.columns(3)
        if dq:
            ok = sum(c["passed"] for c in dq["checks"])
            cards[0].metric("Data checks passed", f"{ok} of {len(dq['checks'])}", border=True)
        if watch:
            inputs, model, past = watch["inputs"], watch["model"], watch["predictions"]
            changed = sum(x["drifted"] for x in inputs["features"])
            cards[1].metric(
                "Inputs that changed",
                f"{changed} of {len(inputs['features'])}",
                help=f"Each input of the attrition model in {month_name(inputs['month'])}, compared with {month_name(inputs['compared_with'])}.",
                border=True,
            )
            ratio, (low, high) = model["snapshots"][-1]["expected_over_observed"], model["calibration_limits"]
            cards[2].metric(
                "Predicted ÷ actual exits",
                "–" if ratio is None else f"{ratio:.2f}",
                help=f"1.00 is perfect. Between {low:g} and {high:g} is allowed; outside it an alert is raised.",
                border=True,
            )
            st.markdown("**Did earlier predictions come true?**")
            if past:
                st.caption(
                    f"Published for {month_name(past['made_for'])}, compared with resignations up to {month_name(past['until'])}."
                )
                table(
                    pd.DataFrame(past["bands"]).T.rename_axis("band").reset_index().assign(band=lambda d: d["band"].map(BANDS)),
                    {
                        "band": "Risk",
                        "teams": "Teams",
                        "people": "People",
                        "expected_exits": number("Expected exits", format="%.0f"),
                        "observed_exits": "Actual exits",
                    },
                )
                st.write(
                    f"{past['teams_outside_range']} of {past['teams_compared']} teams landed outside the range chance allows; "
                    "about 1 in 20 is expected."
                )
            else:
                st.write(
                    f"The first predictions can be checked in {month_name(watch['next_comparison'])}, once six months have passed."
                )
        st.caption(
            "The company is simulated with known effects built in. So the checks show whether the methods find what was planted, not how "
            "well they would do at a real employer."
        )
        st.subheader("Details for analysts")
        if dq:
            with st.expander("Data checks"):
                checks = pd.DataFrame(dq["checks"])
                table(
                    checks.assign(result=checks["passed"].map({True: "✅ Passed", False: "❌ Failed"})),
                    {
                        "description": st.column_config.TextColumn("Check", width="large"),
                        "result": "Result",
                        "failing_rows": "Rows that fail",
                    },
                )
        if watch:
            with st.expander("Has the data changed?"):
                st.caption(
                    f"{month_name(inputs['month'])} against {month_name(inputs['compared_with'])}. 0 means no change; above the limit an alert is raised."
                )
                drift = pd.DataFrame(inputs["features"]).sort_values("psi", ascending=False)
                table(
                    drift.assign(
                        feature=drift["feature"].map(FEATURES),
                        drifted=drift["drifted"].map({True: "🟠 Changed", False: "Stable"}),
                    ),
                    {
                        "feature": "Input",
                        "drifted": "Result",
                        "psi": number("Stability index", format="%.3f"),
                        "limit": number("Limit", format="%.2f"),
                    },
                )
            with st.expander("Does the attrition model still hold?"):
                st.caption(f"Exits in the six months after each month. Predicted ÷ actual may lie between {low:g} and {high:g}.")
                table(
                    pd.DataFrame(model["snapshots"]),
                    {
                        "month": "Month",
                        "people": number("People", format="localized"),
                        "expected_exits": number("Predicted exits", format="%.0f"),
                        "observed_exits": "Actual exits",
                        "expected_over_observed": number("Predicted ÷ actual", format="%.2f"),
                        "roc_auc": number("ROC-AUC", format="%.3f"),
                    },
                )
        fair = js("fairness_metrics.json")
        if fair:
            with st.expander("Does the attrition model treat groups evenly?"):
                groups = pd.DataFrame(fair["groups"])
                groups["group_type"] = groups["group_type"].map({"gender": "Gender", "age_band": "Age"})
                table(
                    groups,
                    {
                        "group_type": "Attribute",
                        "group": "Group",
                        "n": number("Records", format="localized"),
                        "observed_rate": percent("Actual exit rate"),
                        "mean_predicted": percent("Predicted rate"),
                        "flag_rate": percent("Flagged"),
                        "recall": percent("Leavers caught"),
                    },
                )
                names = {
                    "gender_flag_rate_female_minus_male": "Flagged: women minus men",
                    "gender_recall_female_minus_male": "Leavers caught: women minus men",
                    "age_flag_rate_under30_minus_45plus": "Flagged: under 30 minus 45 and over",
                    "age_recall_under30_minus_45plus": "Leavers caught: under 30 minus 45 and over",
                }
                gaps = [
                    {"gap": names.get(g, g), "points": v and 100 * v[0], "low": v and 100 * v[1], "high": v and 100 * v[2]}
                    for g, v in fair["gaps"].items()
                ]
                points = partial(number, format="%+.1f")
                table(
                    pd.DataFrame(gaps),
                    {"gap": "Gap", "points": points("Points"), "low": points("95% low"), "high": points("95% high")},
                )
                st.caption(
                    "The model never sees gender or age. Younger people do leave more often, but the gap in who is flagged is much larger. That is one "
                    f"reason only team figures are shown. The other inputs hint at gender only weakly: {fair['gender_proxy_auc']:.2f}, "
                    "where 0.5 is no hint and 1 is certainty."
                )
        rec = pq("survival_recovery.parquet")
        if "planted" in rec:  # simulated data only
            with st.expander("Do the methods find the effects that were planted?"):
                table(
                    rec.assign(
                        term=rec["term"].map(TERMS).fillna(rec["term"]),
                        ci_covers_planted=rec["ci_covers_planted"].map({True: "✅ Yes", False: "No"}),
                    ),
                    {
                        "term": "Driver of attrition",
                        "planted": number("Planted effect", format="%.2f"),
                        "estimate": number("Found", format="%.2f"),
                        "ci_low": number("95% low", format="%.2f"),
                        "ci_high": number("95% high", format="%.2f"),
                        "ci_covers_planted": "Range holds the planted effect",
                    },
                )
                mob = js("mobility.json")
                if mob:
                    st.write(
                        f"Women's chance of promotion, compared with similar men (log-odds): planted {mob['planted_female_log_odds']:+.2f}, "
                        f"found {mob['female_log_odds']:+.2f} (95% range {mob['ci'][0]:+.2f} to {mob['ci'][1]:+.2f})."
                    )


st.title("People Analytics")
st.caption(
    "How public employers hire, keep and pay people, from real public records. Independent project by Melvin Mathew; "
    "not affiliated with the organisations shown."
)
pages = {
    "Overview": overview,
    "Workforce": opm_view,
    "Attrition": marin_view,
    "Engagement": survey_view,
    "Hiring": None,
    "Pay equity": mcg_view,
    "Sources and checks": sources_view,
    "Product demo": demo_view,
}
for tab, view in zip(st.tabs(list(pages)), pages.values(), strict=True):
    with tab:
        if view:
            view()
            continue
        ads, vacant = st.tabs(["Job announcements", "Vacancies"])
        with ads:
            jobs_view()
        with vacant:
            fulton_view()
