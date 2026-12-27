"""People analytics dashboard. Reads only the aggregated, suppressed outputs of the pipeline.

Run: ``streamlit run app/streamlit_app.py`` after ``python -m pa run``.
"""

from __future__ import annotations

import json
import os
import sys
from pathlib import Path

import altair as alt
import pandas as pd
import streamlit as st

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from pa.kpis import catalogue, latest  # noqa: E402

OUT = Path(os.environ.get("PA_OUTPUTS", ROOT / "data" / "outputs"))

st.set_page_config(page_title="People Analytics", layout="wide")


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


BLUE = "#257de0"  # the one neutral series colour; real-data charts never colour by gender or group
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
    period = st.selectbox(
        "Period", list(m["periods"]), help="The county's two files use different codings, so each has its own model."
    )
    r = m["periods"][period]
    a = r["attrition"]
    chosen = a["models"][a["chosen_model"]]
    tested = a["test_snapshots"]
    span = f"year-end {tested[0]}" if len(tested) == 1 else f"year-ends {tested[0]}–{tested[-1]}"
    st.caption(
        f"Marin County, California. Target: {m['label']}. Tested on {span}: {a['test_exits']} exits in {a['test_rows']:,} records."
    )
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
    st.subheader("Does it treat groups evenly?")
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
    st.dataframe(
        g[["group_type", "group", "n", "observed_rate", "mean_predicted", "calibration_ratio", "flag_rate", "recall"]],
        hide_index=True,
        column_config={
            "group_type": "Attribute",
            "group": "Group",
            "n": "Records",
            "observed_rate": st.column_config.NumberColumn("Actual exit rate", format="percent"),
            "mean_predicted": st.column_config.NumberColumn("Predicted rate", format="percent"),
            "calibration_ratio": st.column_config.NumberColumn("Predicted ÷ actual", format="%.2f"),
            "flag_rate": st.column_config.NumberColumn("Flagged", format="percent"),
            "recall": st.column_config.NumberColumn("Leavers caught", format="percent"),
        },
    )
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
    st.subheader("Expected and actual exits by department")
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
        use_container_width=True,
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


kpis = pq("kpi_unit_month.parquet")
if kpis.empty:
    st.error(f"No pipeline outputs found in {OUT}. Run `python -m pa run` first.")
    st.stop()

cat = catalogue()
dq = js("dq_report.json")
st.title("People Analytics & Automation")
st.warning(
    "Synthetic data: every tab except **Real data** shows a simulated company built to test the pipeline, "
    "not a real organisation or person."
)

if dq and not dq.get("passed"):
    st.error("The latest run failed its data-quality checks. The synthetic-company figures below are from an earlier run.")

units = ["All"] + sorted(u for u in kpis["business_unit"].unique() if u != "All")
unit = st.sidebar.selectbox("Business unit", units, format_func=lambda u: "Company" if u == "All" else u)
st.sidebar.caption(f"As of {pd.Timestamp(kpis['month'].max()):%B %Y}")
st.sidebar.caption(
    "Data quality: " + ("all checks passed" if dq.get("passed") else "FAILED – do not circulate" if dq else "not run")
)
st.sidebar.caption("Groups under 10 people, and counts of 1 to 9 people, are hidden.")

tabs = st.tabs(
    ["Overview", "Attrition risk", "Hiring", "Pay equity", "Workforce plan", "Model evidence", "Data quality", "Real data"]
)

with tabs[0]:
    lat = latest(kpis)
    row = lat[lat["business_unit"] == unit].set_index("kpi")
    shown = [
        "headcount",
        "voluntary_attrition_12m",
        "regretted_attrition_12m",
        "internal_fill_rate_12m",
        "time_to_fill_days",
        "offer_acceptance_12m",
        "cost_per_hire_eur_12m",
        "engagement",
    ]
    cols = st.columns(4)
    for i, k in enumerate(shown):
        spec = cat[k]
        v = row["value"].get(k)
        d = row["change"].get(k)
        inverse = spec["better"] == "lower"
        cols[i % 4].metric(
            spec["label"],
            fmt(v, spec["unit"]),
            delta(d, spec["unit"]),
            delta_color="inverse" if inverse else "normal" if spec["better"] == "higher" else "off",
            help=spec["definition"],
        )
    k = st.selectbox("Trend", list(cat), format_func=lambda x: cat[x]["label"], index=list(cat).index("voluntary_attrition_12m"))
    trend = kpis[(kpis["kpi"] == k) & (kpis["business_unit"].isin(["All", unit]))].dropna(subset=["value"])
    st.altair_chart(
        alt.Chart(trend)
        .mark_line()
        .encode(
            x=alt.X("month:T", title=None),
            y=alt.Y("value:Q", title=cat[k]["label"], scale=alt.Scale(zero=False)),
            color=alt.Color("business_unit:N", title=None),
        ),
        use_container_width=True,
    )
    alerts = js("alerts.json") or []
    mine = [a for a in alerts if unit == "All" or a["scope"] == unit or str(a["scope"]).startswith(unit + " - ")]
    st.subheader("Alerts")
    for a in mine:
        (st.error if a["severity"] == "high" else st.warning)(
            f"**{a['rule'].replace('_', ' ')}** · {a['scope']} — {a['message']}"
        )
    if not mine:
        st.caption("No alerts this month.")

with tabs[1]:
    risk = pq("attrition_team_risk.parquet")
    m = js("attrition_metrics.json")
    st.caption("Expected voluntary exits in the next six months, by team. No individual is scored or shown.")
    if not risk.empty:
        view = risk if unit == "All" else risk[risk["business_unit"] == unit]
        st.dataframe(
            view.drop(columns=["as_of"]),
            use_container_width=True,
            hide_index=True,
            column_config={"expected_rate_6m": st.column_config.NumberColumn("rate", format="percent")},
        )
    tv = m.get("team_validation") if m else None
    if tv and tv["high_over_normal"]:
        b = tv["bands"]
        lo, hi = tv["high_over_normal_ci"] or (None, None)
        st.caption(
            f"Backtest of the bands on past data: teams marked high lost {b['high']['observed_rate']:.1%} in six months "
            f"(predicted {b['high']['expected_rate']:.1%}), normal teams {b['normal']['observed_rate']:.1%}. Ratio "
            f"{tv['high_over_normal']:.2f}×" + (f", 95% CI {lo:.2f} to {hi:.2f}." if lo is not None else ".")
        )
    if m:
        chosen = m["chosen_model"]
        st.markdown(f"**Model shipped:** {chosen.replace('_', ' ')} — {m['selection_rule']}.")
        perf = pd.DataFrame(m["models"]).T[["pr_auc", "roc_auc", "brier", "recall_at_capacity", "precision_at_capacity"]]
        st.dataframe(perf.astype(float).style.format("{:.3f}", na_rep="hidden"), use_container_width=True)
        lo, hi = m["lightgbm_minus_logistic_pr_auc_ci"]
        st.caption(
            f"LightGBM minus logistic PR-AUC, 95% CI: {lo:+.3f} to {hi:+.3f}. Test prevalence "
            f"{m['test_prevalence']:.1%}; capacity = top 10% of the workforce."
        )
    imp = pq("attrition_importance.parquet")
    if not imp.empty:
        st.altair_chart(
            alt.Chart(imp)
            .mark_bar()
            .encode(
                x=alt.X("mean_abs_contribution:Q", title="mean |contribution| to log-odds"),
                y=alt.Y("feature:N", sort="-x", title=None),
            ),
            use_container_width=True,
        )

with tabs[2]:
    funnel = pq("funnel_by_source.parquet")
    quality = pq("source_quality.parquet")
    if not funnel.empty:
        year = st.selectbox("Year", sorted(funnel["year"].unique(), reverse=True))
        f = funnel[funnel["year"] == year].melt(
            id_vars="source",
            value_vars=["applications", "screened", "interviewed", "offered", "hired"],
            var_name="stage",
            value_name="n",
        )
        st.altair_chart(
            alt.Chart(f)
            .mark_bar()
            .encode(
                x=alt.X("stage:N", sort=["applications", "screened", "interviewed", "offered", "hired"], title=None),
                y=alt.Y("n:Q", scale=alt.Scale(type="symlog")),
                color="source:N",
                xOffset="source:N",
            ),
            use_container_width=True,
        )
    if not quality.empty:
        st.subheader("Hiring-source quality (company)")
        st.caption("Process outcomes of external hires by source. Not a prediction about any candidate.")
        st.dataframe(quality, use_container_width=True, hide_index=True)
    km = pq("retention_by_source.parquet")
    if not km.empty:
        st.caption("Kaplan-Meier voluntary retention by hire source")
        st.dataframe(km, use_container_width=True, hide_index=True)

with tabs[3]:
    pay = pq("pay_equity.parquet")
    st.caption(
        "Adjusted gap = women's pay shortfall within a job category after country, tenure and rating. "
        "≥ 5% triggers a joint pay assessment under the EU Pay Transparency Directive."
    )
    if not pay.empty:
        p = pay[pay["status"] != "suppressed"]
        bars = (
            alt.Chart(p)
            .mark_bar()
            .encode(
                y=alt.Y("category:N", sort="-x", title=None),
                x=alt.X("adjusted_gap_pct:Q", title="adjusted gap %"),
                color=alt.condition("datum.status == 'flag'", alt.value("#b3261e"), alt.value("#8aa1c1")),
            )
        )
        err = alt.Chart(p).mark_rule().encode(y="category:N", x="adjusted_ci_low_pct:Q", x2="adjusted_ci_high_pct:Q")
        rule = alt.Chart(pd.DataFrame({"x": [5]})).mark_rule(strokeDash=[4, 4]).encode(x="x:Q")
        st.altair_chart(bars + err + rule, use_container_width=True)
        st.dataframe(
            pay.drop(columns=["planted_gap_pct", "ci_covers_planted"], errors="ignore"), use_container_width=True, hide_index=True
        )

with tabs[4]:
    hist = pq("headcount_history.parquet")
    fc = pq("headcount_forecast.parquet")
    if not hist.empty and not fc.empty:
        if unit == "All":
            hist = hist.groupby("month", as_index=False)["headcount"].sum()
            fc = pd.DataFrame(js("forecast.json")["company"]).assign(month=lambda d: pd.to_datetime(d["month"]))
        else:
            hist, fc = hist[hist["business_unit"] == unit], fc[fc["business_unit"] == unit]
        both = pd.concat(
            [
                hist.assign(kind="actual")[["month", "headcount", "kind"]],
                fc.rename(columns={"forecast_headcount": "headcount"}).assign(kind="forecast")[["month", "headcount", "kind"]],
            ]
        )
        lines = (
            alt.Chart(both)
            .mark_line(point=True)
            .encode(x=alt.X("month:T", title=None), y=alt.Y("headcount:Q", scale=alt.Scale(zero=False)), strokeDash="kind:N")
        )
        band = (
            alt.Chart(fc)
            .mark_area(opacity=0.25)
            .encode(
                x="month:T",
                y=alt.Y("forecast_low:Q", title="headcount"),
                y2="forecast_high:Q",
                tooltip=["month:T", "forecast_low:Q", "forecast_headcount:Q", "forecast_high:Q"],
            )
        )
        st.altair_chart(band + lines, use_container_width=True)
    f = js("forecast.json")
    if f:
        rng = f["intervals"]
        st.caption(
            f"Method: {f['published_model'].replace('_', ' ')}, the one with the lowest error in the backtest below. The band is an "
            f"{rng['level']:.0%} range; in the backtest it held {rng['coverage']:.0%} of unit values and "
            f"{rng['company_coverage']:.0%} of company values."
        )
        st.caption("Rolling-origin backtest, mean MASE over all units and origins (lower is better; 1.0 = in-sample naive):")
        st.dataframe(pd.DataFrame({"mean MASE": f["mean_mase"], "median MASE": f["median_mase"]}), use_container_width=True)

with tabs[5]:
    st.markdown(
        "The data are synthetic with **planted effects**, so methods are graded on whether they recover "
        "what was planted, not on real-world accuracy."
    )
    rec = pq("survival_recovery.parquet")
    if not rec.empty:
        st.subheader("Attrition drivers: planted vs recovered (discrete-time hazard)")
        st.dataframe(rec, use_container_width=True, hide_index=True)
    fair = js("fairness_metrics.json")
    if fair:
        st.subheader("Fairness audit of the attrition model")
        st.dataframe(pd.DataFrame(fair["groups"]), use_container_width=True, hide_index=True)
        st.json(fair["gaps"])
        st.caption(f"Gender proxy AUC from the model's features: {fair['gender_proxy_auc']:.3f} (0.5 = no proxy).")
    mob = js("mobility.json")
    if mob:
        st.subheader("Promotion gap")
        st.write(
            f"Women's promotion log-odds vs men, same rating, level and time since promotion: "
            f"{mob['female_log_odds']:+.3f} (95% CI {mob['ci'][0]:+.3f} to {mob['ci'][1]:+.3f}); "
            f"planted {mob['planted_female_log_odds']:+.2f}."
        )

with tabs[6]:
    if dq:
        st.dataframe(
            pd.DataFrame(dq["checks"]).drop(columns=["detail"], errors="ignore"), use_container_width=True, hide_index=True
        )
    watch = js("monitoring.json")
    if watch:
        inputs, model, past = watch["inputs"], watch["model"], watch["predictions"]
        st.subheader("Has the data changed?")
        st.caption(
            f"Each model input in {inputs['month']} against {inputs['compared_with']}. The stability index is 0 when nothing changed; "
            "above its limit an alert is raised."
        )
        st.dataframe(
            pd.DataFrame(inputs["features"]).sort_values("psi", ascending=False), use_container_width=True, hide_index=True
        )
        st.subheader("Does the attrition model still hold?")
        low, high = model["calibration_limits"]
        st.caption(f"Expected and observed exits in the six months after each month. Allowed ratio: {low:g} to {high:g}.")
        st.dataframe(pd.DataFrame(model["snapshots"]), use_container_width=True, hide_index=True)
        st.subheader("Did earlier predictions come true?")
        if past:
            st.caption(f"Published for {past['made_for']}, compared with voluntary exits up to {past['until']}.")
            st.dataframe(
                pd.DataFrame(past["bands"]).T.rename_axis("band").reset_index(), use_container_width=True, hide_index=True
            )
            st.write(
                f"{past['teams_outside_range']} of {past['teams_compared']} teams landed outside the range chance allows; "
                "about 1 in 20 is expected."
            )
        else:
            st.write(f"The first predictions can be checked in {watch['next_comparison']}, once six months have passed.")

with tabs[7]:
    st.info(
        "Real public records from four US public employers, shown as aggregates. The business-unit filter does not apply here."
    )
    views = st.tabs(["Federal workforce", "Pay equity: Montgomery County", "Attrition: Marin County", "Vacancies: Fulton County"])
    with views[0]:
        opm_view()
    with views[1]:
        mcg_view()
    with views[2]:
        marin_view()
    with views[3]:
        fulton_view()
