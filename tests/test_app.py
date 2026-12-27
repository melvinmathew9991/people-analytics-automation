"""The dashboard renders from the committed outputs, with and without each source."""

from __future__ import annotations

import json
import shutil
from pathlib import Path

import pandas as pd
import pytest
import streamlit as st
from streamlit.testing.v1 import AppTest

from pa import cli

ROOT = Path(__file__).resolve().parents[1]
OUTPUTS = ROOT / "data" / "outputs"


def _app(monkeypatch: pytest.MonkeyPatch, outputs: Path) -> AppTest:
    monkeypatch.setenv("PA_OUTPUTS", str(outputs))
    st.cache_data.clear()  # the loaders cache by file name
    return AppTest.from_file(str(ROOT / "app" / "streamlit_app.py"), default_timeout=60).run()


def _tab(at, label: str):
    """A tab of the page, or with 'Product demo/KPIs' a tab inside one."""
    for name in label.split("/"):
        at = next(t for t in at.tabs if t.label == name)
    return at


def test_real_data_tabs_render_every_choice(monkeypatch) -> None:
    at = _app(monkeypatch, OUTPUTS)
    assert not at.exception and at.tabs[0].label == "Overview"
    assert not [i for i in at.info if "Not run yet" in i.value]
    # raw values, not positions: AppTest applies a selectbox's format_func twice when picking by position
    choices = {
        "Department": ["DEPARTMENT OF DEFENSE", "NATIONAL AERONAUTICS AND SPACE ADMINISTRATION", "All"],
        "Measure": [
            "quit_rate_12m",
            "retirement_rate_12m",
            "rif_or_termination_rate_12m",
            "separation_rate_12m",
            "new_hires_12m",
        ],
        "Group by": ["age_bracket", "supervisory", "occupational_category", "length_of_service"],
        "Period": ["2022-2026", "2013-2020"],
        "Compare by": ["tenure", "role", "age", "gender", "race", "agency"],
        "Figure": ["median_applications", "announcements", "selection_rate"],
        "Split by": ["occupation", "open_to", "assessment", "agency"],
    }
    for label, values in choices.items():
        for v in values:
            next(s for s in at.selectbox if s.label == label).set_value(v).run()
            assert not at.exception, (label, v)
            assert next(s for s in at.selectbox if s.label == label).value == v


def test_missing_real_data_shows_how_to_run_it(monkeypatch, tmp_path: Path) -> None:
    out = tmp_path / "outputs"
    shutil.copytree(OUTPUTS, out, ignore=shutil.ignore_patterns(*cli.REAL_DATA))
    at = _app(monkeypatch, out)
    assert not at.exception
    assert {i.value for i in at.info if "Not run yet" in i.value} == {f"Not run yet: `python -m pa {t}`." for t in cli.REAL_DATA}
    assert any("not loaded yet" in i.value for i in _tab(at, "Overview").info)


def test_real_data_does_not_need_the_simulated_company(monkeypatch, tmp_path: Path) -> None:
    for name in cli.REAL_DATA:
        shutil.copytree(OUTPUTS / name, tmp_path / name)
    at = _app(monkeypatch, tmp_path)
    assert not at.exception and len(_tab(at, "Overview").metric) == 6
    assert [i.value for i in _tab(at, "Product demo").info] == ["Not run yet: `python -m pa run`."]


def test_the_overview_shows_the_published_figures(monkeypatch) -> None:
    at = _app(monkeypatch, OUTPUTS)
    survey = json.loads((OUTPUTS / "fevs" / "fevs_summary.json").read_text())["overall"]["2024"]
    jobs = json.loads((OUTPUTS / "usajobs" / "usajobs_summary.json").read_text())["last_settled_year"]
    shown = {m.label: m.value for m in _tab(at, "Overview").metric}
    assert shown["Engagement"] == f"{survey['engagement']:.0f}%"
    assert shown["Looking for another job"] == f"{survey['another_job']:.0f}%"
    assert shown["Job ads with someone selected"] == f"{jobs['selection_rate']:.0%}"


# label on the page, KPI name, how the figure is written
CARDS = [
    ("Headcount", "headcount", "{:,.0f}"),
    ("Voluntary attrition", "voluntary_attrition_12m", "{:.1%}"),
    ("Regretted attrition", "regretted_attrition_12m", "{:.1%}"),
    ("Internal fill rate", "internal_fill_rate_12m", "{:.1%}"),
    ("Days to fill a job", "time_to_fill_days", "{:.0f}"),
    ("Offer acceptance", "offer_acceptance_12m", "{:.1%}"),
    ("Cost per external hire", "cost_per_hire_eur_12m", "€{:,.0f}"),
    ("Engagement (1 to 5)", "engagement", "{:.2f}"),
]


def test_every_business_unit_shows_its_published_figures(monkeypatch) -> None:
    kpis = pd.read_parquet(OUTPUTS / "kpi_unit_month.parquet")
    risk = pd.read_parquet(OUTPUTS / "attrition_team_risk.parquet")
    now = kpis[kpis["month"] == kpis["month"].max()].set_index(["business_unit", "kpi"])["value"]
    at = _app(monkeypatch, OUTPUTS)
    units = sorted(kpis["business_unit"].unique())
    assert len(units) == 7
    blanks = 0
    for unit in units:
        next(s for s in at.selectbox if s.label == "Business unit").set_value(unit).run()
        assert not at.exception, unit
        cards = {m.label: m.value for m in _tab(at, "Product demo/KPIs").metric}
        assert len(cards) == len(CARDS)
        for label, kpi, style in CARDS:
            value = now[unit, kpi]
            blanks += pd.isna(value)
            assert cards[label] == ("–" if pd.isna(value) else style.format(value)), (unit, kpi)
        teams = _tab(at, "Product demo/Attrition").dataframe[0].value
        assert set(teams["org_unit"]) == set(risk.loc[(risk["business_unit"] == unit) | (unit == "All"), "org_unit"])
    assert blanks  # hidden figures were on the page too, shown as a dash


def test_a_failed_quality_report_is_shown(monkeypatch, tmp_path: Path) -> None:
    out = tmp_path / "outputs"
    shutil.copytree(OUTPUTS, out)
    report = json.loads((out / "dq_report.json").read_text())
    (out / "dq_report.json").write_text(json.dumps({**report, "passed": False}))
    at = _app(monkeypatch, out)
    assert not at.exception and any("failed its data-quality checks" in e.value for e in at.error)


def test_every_alert_and_code_has_a_plain_name(monkeypatch) -> None:
    alerts = json.loads((OUTPUTS / "alerts.json").read_text())
    at = _app(monkeypatch, OUTPUTS)
    titles = [e.label for e in _tab(at, "Product demo/KPIs").expander]
    assert sum(int(t.rsplit(" ", 1)[1]) for t in titles) == len(alerts) and len(titles) == len({a["rule"] for a in alerts})
    texts = titles + [m.value for e in _tab(at, "Product demo/KPIs").expander for m in e.markdown]
    assert len(texts) > len(titles) and not [t for t in texts if "_" in t or "|" in t]
    assert all(any(a["scope"].replace("|", ", level ") in t for t in texts) for a in alerts)
    assert [t.startswith("🔴") for t in titles] == sorted((t.startswith("🔴") for t in titles), reverse=True)
    risk = _tab(at, "Product demo/Attrition").dataframe[0].value
    assert not risk["top_drivers"].str.contains("_").any() and set(risk["band"]) <= {"🔴 High", "🟠 Watch", "⚪ Normal", "Hidden"}


def test_every_page_choice_works(monkeypatch) -> None:
    at = _app(monkeypatch, OUTPUTS)
    for label in ("Show", "Year", "Hiring source"):
        box = next(s for s in at.selectbox if s.label == label)
        values = pd.read_parquet(OUTPUTS / "kpi_unit_month.parquet")["kpi"].unique() if label == "Show" else None
        if label == "Year":
            values = pd.read_parquet(OUTPUTS / "funnel_by_source.parquet")["year"].unique()
        if label == "Hiring source":
            values = pd.read_parquet(OUTPUTS / "funnel_by_source.parquet")["source"].unique()
        for v in values:
            box.set_value(v).run()
            assert not at.exception, (label, v)


def test_the_simulated_company_is_named_as_such_and_only_in_its_tab(monkeypatch) -> None:
    at = _app(monkeypatch, OUTPUTS)
    demo = _tab(at, "Product demo")
    assert demo.info[0].value.startswith("**Simulated company.**")  # above the inner tabs, so it is on every one of them
    company = {t.label for t in demo.tabs}
    assert company == {"KPIs", "Attrition", "Hiring", "Pay equity", "Workforce plan", "Checks"}
    assert "Business unit" in [b.label for b in demo.selectbox]
    for name in ("Overview", "Workforce", "Attrition", "Engagement", "Hiring", "Pay equity", "Sources and checks"):
        page = _tab(at, name)
        assert "Business unit" not in [b.label for b in page.selectbox], name
