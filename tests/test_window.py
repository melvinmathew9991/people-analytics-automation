"""The monthly run moves forward one month at a time, and a new month leaves earlier ones alone."""

from __future__ import annotations

from dataclasses import replace
from datetime import date

import pandas as pd
import pytest

from pa import cli, config, generator
from pa.models.attrition import split_points

STABLE = {
    "hris_workers.csv": ["Worker_ID", "Legal_Name", "Hire_Date", "Date_of_Birth", "Gender"],
    "ats_applications.csv": ["Req_ID", "Candidate_ID", "Candidate_Name", "Source", "Applied_Date", "Final_Stage"],
    "perf_reviews.csv": ["Worker_ID", "Review_Year", "Rating"],
    "survey_responses.csv": ["Response_ID", "Worker_ID", "Survey_Date", "Engagement_Score"],
    "payroll_headcount.csv": ["Pay_Period", "Legal_Entity", "Paid_Headcount"],
}


@pytest.fixture(scope="module")
def windows(tmp_path_factory) -> dict[int, dict[str, pd.DataFrame]]:
    found = {}
    for months in (60, 61, 64):
        out = tmp_path_factory.mktemp(f"w{months}")
        generator.generate(replace(config.SimConfig(), n_initial=400, months=months), out=out)
        found[months] = {name: pd.read_csv(out / name) for name in STABLE}
    return found


def test_history_does_not_change_when_months_are_added(windows) -> None:
    for before, after in ((60, 61), (61, 64)):
        for name, cols in STABLE.items():
            old, new = windows[before][name][cols], windows[after][name][cols]
            if name == "ats_applications.csv" and before == 60:  # open requisitions share the reference run's name stream
                old, new = old.drop(columns="Candidate_Name"), new.drop(columns="Candidate_Name")
            assert len(new) >= len(old)
            pd.testing.assert_frame_equal(old, new.iloc[: len(old)])


def test_a_longer_window_reaches_the_new_month(windows) -> None:
    assert windows[60]["payroll_headcount.csv"]["Pay_Period"].max() == "2026-09-30"
    assert windows[61]["payroll_headcount.csv"]["Pay_Period"].max() == "2026-10-31"
    hired = pd.to_datetime(windows[64]["hris_workers.csv"]["Hire_Date"])
    assert hired.max() >= pd.Timestamp("2027-01-01")


def test_months_through() -> None:
    today = date(2026, 12, 26)
    assert config.months_through("2026-09") == 60
    assert config.months_through("latest", today) == 62 and config.months_through("latest", date(2027, 1, 2)) == 63
    for bad, why in (("2026-12", "not over yet"), ("2026-08", "2026-09 or later"), ("soon", "YYYY-MM")):
        with pytest.raises(ValueError, match=why):
            config.months_through(bad, today)


def test_split_moves_with_the_window_and_keeps_the_embargo() -> None:
    assert split_points(60) == (36, 42) and split_points(62) == (36, 42) and split_points(63) == (39, 45)
    for months in range(60, 100):
        last, first = split_points(months)
        assert first - last == 6 and last % 3 == 0
        assert months - 1 - 6 - first >= 9  # at least four test snapshots with a full six-month outcome


def test_command_line(monkeypatch, tmp_path) -> None:
    seen = []
    monkeypatch.setattr(cli, "run", lambda paths, sim, **k: seen.append(sim.months) or {})
    assert cli.main(["run", "--base", str(tmp_path)]) == 0
    assert cli.main(["run", "--base", str(tmp_path), "--through", "2026-10"]) == 0
    assert seen == [60, 61]
    with pytest.raises(SystemExit):
        cli.main(["run", "--through", "1999-01"])
