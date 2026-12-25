"""The dashboard renders from the committed outputs, with and without the real-data tracks."""

from __future__ import annotations

import shutil
from pathlib import Path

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
    shutil.copytree(OUTPUTS, out, ignore=shutil.ignore_patterns("opm", "mcg", "marin"))
    at = _app(monkeypatch, out)
    assert not at.exception
    assert [i.value for i in at.info if "Not run yet" in i.value] == [
        f"Not run yet: `python -m pa {t}`." for t in ("opm", "mcg", "marin")
    ]
