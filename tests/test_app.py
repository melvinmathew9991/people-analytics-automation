"""The dashboard renders from the committed outputs, with and without the real-data tracks."""

from __future__ import annotations

import json
import shutil
from pathlib import Path

import pandas as pd
import pytest
import streamlit as st
from streamlit.testing.v1 import AppTest

ROOT = Path(__file__).resolve().parents[1]
OUTPUTS = ROOT / "data" / "outputs"


def _app(monkeypatch: pytest.MonkeyPatch, outputs: Path) -> AppTest:
    monkeypatch.setenv("PA_OUTPUTS", str(outputs))
    st.cache_data.clear()  # the loaders cache by file name
    return AppTest.from_file(str(ROOT / "app" / "streamlit_app.py"), default_timeout=60).run()


def test_real_data_tab_renders_every_choice(monkeypatch) -> None:
    at = _app(monkeypatch, OUTPUTS)
    assert not at.exception and "Real data" in [t.label for t in at.tabs]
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
    }
    for label, values in choices.items():
        for v in values:
            next(s for s in at.selectbox if s.label == label).set_value(v).run()
            assert not at.exception, (label, v)
            assert next(s for s in at.selectbox if s.label == label).value == v


def test_missing_real_data_shows_how_to_run_it(monkeypatch, tmp_path: Path) -> None:
    out = tmp_path / "outputs"
    shutil.copytree(OUTPUTS, out, ignore=shutil.ignore_patterns("opm", "mcg", "marin", "fulton"))
    at = _app(monkeypatch, out)
    assert not at.exception
    assert [i.value for i in at.info if "Not run yet" in i.value] == [
        f"Not run yet: `python -m pa {t}`." for t in ("opm", "mcg", "marin", "fulton")
    ]


# label on the page, KPI name, how the figure is written
CARDS = [
    ("Headcount (month end)", "headcount", "{:,.0f}"),
    ("Voluntary attrition (rolling 12 months)", "voluntary_attrition_12m", "{:.1%}"),
    ("Regretted attrition (rolling 12 months)", "regretted_attrition_12m", "{:.1%}"),
    ("Internal fill rate (rolling 12 months)", "internal_fill_rate_12m", "{:.1%}"),
    ("Time to fill (median days, filled in month)", "time_to_fill_days", "{:.0f}"),
    ("Offer acceptance (rolling 12 months)", "offer_acceptance_12m", "{:.1%}"),
    ("Cost per external hire (rolling 12 months, EUR)", "cost_per_hire_eur_12m", "€{:,.0f}"),
    ("Engagement (latest survey score, 1-5)", "engagement", "{:.2f}"),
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
        next(s for s in at.sidebar.selectbox if s.label == "Business unit").set_value(unit).run()
        assert not at.exception, unit
        cards = {m.label: m.value for m in at.tabs[0].metric}
        assert len(cards) == len(CARDS)
        for label, kpi, style in CARDS:
            value = now[unit, kpi]
            blanks += pd.isna(value)
            assert cards[label] == ("–" if pd.isna(value) else style.format(value)), (unit, kpi)
        teams = at.tabs[1].dataframe[0].value
        assert set(teams["org_unit"]) == set(risk.loc[(risk["business_unit"] == unit) | (unit == "All"), "org_unit"])
    assert blanks  # hidden figures were on the page too, shown as a dash


def test_a_failed_quality_report_is_shown(monkeypatch, tmp_path: Path) -> None:
    out = tmp_path / "outputs"
    shutil.copytree(OUTPUTS, out)
    report = json.loads((out / "dq_report.json").read_text())
    (out / "dq_report.json").write_text(json.dumps({**report, "passed": False}))
    at = _app(monkeypatch, out)
    assert not at.exception and any("failed its data-quality checks" in e.value for e in at.error)
