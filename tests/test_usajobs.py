"""Federal job announcements: cleaning, outcome timing and the model, on made-up files. Offline."""

from __future__ import annotations

import json

import numpy as np
import pandas as pd
import pytest
from sklearn.metrics import average_precision_score

from pa import usajobs
from pa.config import OUTPUTS
from pa.download import DownloadError
from pa.models import common, holdout


def day(text: str) -> str:
    """A date as a spreadsheet stores it."""
    return str((pd.Timestamp(text) - pd.Timestamp("1899-12-30")).days)


def ads(n: int, seed: int = 0) -> pd.DataFrame:
    """Announcements over the whole period; more applications make a selection more likely."""
    rng = np.random.default_rng(seed)
    opened = pd.Timestamp("2019-10-01") + pd.to_timedelta(rng.integers(0, 1530, n), unit="D")
    applications = rng.poisson(rng.choice([0.5, 5, 40], n))
    chosen = (rng.random(n) < 0.35 + 0.25 * (applications > 10)) & (applications > 0)
    epoch = pd.Timestamp("1899-12-30")
    return pd.DataFrame(
        {
            "USAJOBS_Control_Number": [f"{seed}-{i}" for i in range(n)],
            "Agency": rng.choice(["Agency A", "Agency B"], n),
            "Bureau": [f"Bureau {i}" for i in rng.integers(0, 30, n)],
            "Job_Series_Number": rng.choice(["'0610", "'2210", "'0301"], n),
            "Job_Series_Title": rng.choice(["Nurse", "IT", "Clerk"], n),
            "Grade": rng.choice(["'05/06/07", "'12", "NULL"], n),
            "Vacancy_Announcement_Types": rng.choice(["DE", "ST, IMP", "IMP", "NULL"], n),
            "Appointment_Type": rng.choice(["Permanent", "Term"], n),
            "Announcement_Open_Date": [str((d - epoch).days) for d in opened],
            "Announcement_Close_Date": [str((d - epoch).days + 10) for d in opened],
            "Application_Limit_Set?": rng.choice(["Yes", "No"], n),
            "Assessment_Groupings": rng.choice(["Questionnaire", "Test"], n),
            "Total_Applications": applications.astype(str),
            "Selection_Made_off_this_Job_Announcement": np.where(chosen, "Yes", "No"),
        }
    )


def test_cleaning_says_what_was_left_out_and_why() -> None:
    raw = ads(7)
    raw["Announcement_Open_Date"], raw["Announcement_Close_Date"] = day("2023-01-02"), day("2023-01-11")
    raw.loc[1, "USAJOBS_Control_Number"] = raw.loc[0, "USAJOBS_Control_Number"]
    raw.loc[2, "Announcement_Close_Date"] = day("2022-12-01")  # closed before it opened
    raw.loc[3, "Announcement_Close_Date"] = day("2024-01-02")
    raw.loc[4, "Total_Applications"] = "NULL"
    raw.loc[5, "Selection_Made_off_this_Job_Announcement"] = "NULL"
    raw.loc[6, ["Grade", "Job_Series_Number", "Announcement_Open_Date"]] = ["'05/06/07", "'0610", "2023-01-02"]
    df, lost = usajobs.clean(raw)
    assert lost == {
        "rows": 7,
        "same_announcement_again": 1,
        "no_or_impossible_dates": 1,
        "still_open": 1,
        "applications_not_given": 1,
        "outcome_not_given": 1,
        "used": 2,
    }
    row = df.set_index("id").loc["0-6"]
    assert (row["days_open"], row["grade_low"], row["family"]) == (10, 5, "0600")
    assert row["opened"] == pd.Timestamp("2023-01-02")


def test_audience_is_the_widest_group_that_may_apply() -> None:
    got = usajobs.audience(pd.Series(["DE, ST, IMP", "ST, IMP", "IMP", None]))
    assert got.tolist() == ["The public", "Federal employees", "The agency's own staff", "Not said"]


def test_recent_announcements_have_no_outcome_yet() -> None:
    df, _ = usajobs.clean(ads(6000))
    assert usajobs.settled(df)["closed"].max() <= pd.Timestamp("2023-07-04")
    q = usajobs.quarters(df).set_index("quarter")["selection_rate"]
    assert pd.notna(q[pd.Timestamp("2023-04-01")]) and q[pd.Timestamp("2023-07-01") :].isna().all()


def test_a_small_run_trains_on_earlier_announcements(monkeypatch, tmp_path) -> None:
    books = {name: ads(3000, i) for i, name in enumerate(usajobs.FILES)}
    fetched = []

    def fetch(url, dest):
        fetched.append(url)
        dest.write_bytes(b"book")
        return dest

    monkeypatch.setattr(usajobs, "fetch", fetch)
    monkeypatch.setattr(usajobs, "read_xlsx", lambda path: books[path.stem])
    base, out = tmp_path / "raw", tmp_path / "out"
    s = usajobs.run(base=base, out=out)
    m = s["model"]
    assert m["train_closed"][1] < m["test_closed"][0] and m["test_closed"][1] <= "2023-07-04"
    df, _ = usajobs.clean(pd.concat(books.values()))
    known = usajobs.settled(df)
    assert m["train_rows"] + m["test_rows"] == (known["applications"] > 0).sum() < len(known)  # nobody applied: left out
    assert m["models"][m["chosen_model"]]["pr_auc"] > m["models"]["base_rate"]["pr_auc"]
    groups = pd.read_parquet(out / "usajobs_groups.parquet")
    assert (groups["announcements"] >= usajobs.MIN_ADS).all()
    assert groups.loc[groups["group"] == "None", "selection_rate"].tolist() == [0]
    assert json.loads((out / "usajobs_summary.json").read_text()) == s and not list(base.glob("*.xlsx"))
    usajobs.run(base=base, out=out)
    assert len(fetched) == 3


def test_source_problems_stop_the_run(monkeypatch, tmp_path) -> None:
    with pytest.raises(usajobs.USAJobsError, match="no cached hiring files"):
        usajobs.run(download_first=False, base=tmp_path)
    monkeypatch.setattr(usajobs, "read_xlsx", lambda path: ads(5).drop(columns="Agency"))
    with pytest.raises(usajobs.USAJobsError, match="missing columns"):
        usajobs.convert(tmp_path / "x.xlsx", tmp_path / "x.parquet")

    def offline(url, dest):
        raise DownloadError("offline")

    monkeypatch.setattr(usajobs, "fetch", offline)
    with pytest.raises(usajobs.USAJobsError, match="offline"):
        usajobs.download(tmp_path)
    df, _ = usajobs.clean(ads(500))
    with pytest.raises(usajobs.USAJobsError, match="both outcomes"):
        usajobs.model(df.assign(selected=1))


# ---------------------------------------------------------------- the shared train-then-test comparison
def test_resamples_repeat_exactly_and_keep_groups_together() -> None:
    groups = np.array(["a", "a", "b", "b", "b"])
    whole = common.bootstrap(groups, 5, lambda times: [np.ptp(times[:2]), np.ptp(times[2:])])
    assert not whole.any()  # a group is drawn as a whole or not at all
    a, b = (common.bootstrap(None, 50, lambda times: times @ np.arange(50)) for _ in range(2))
    assert np.array_equal(a, b) and a.std() > 0


def test_the_fast_pr_auc_equals_scikit_learn() -> None:
    """Also with equal scores, and with every row repeated as often as it was drawn."""
    rng = np.random.default_rng(1)
    y, p = rng.integers(0, 2, 400), rng.random(400).round(1)
    fast = common.pr_auc(y, p)
    for _ in range(20):
        times = np.bincount(rng.integers(0, 400, 400), minlength=400)
        rows = np.repeat(np.arange(400), times)
        assert np.isclose(fast(times), average_precision_score(y[rows], p[rows]), rtol=1e-12)
    groups = rng.integers(0, 60, 400)
    slow = common.cluster_bootstrap(groups, lambda i: average_precision_score(y[i], p[i]))
    assert np.allclose(common.pr_auc_ci(groups, y, p), slow, rtol=1e-12)
    assert common.pr_auc_ci(groups, y, p, p) == (0.0, 0.0)


def test_protected_attributes_and_leaks_are_refused() -> None:
    from pa.models.leakage import LeakageError

    rng = np.random.default_rng(0)
    d = pd.DataFrame({"x": rng.normal(size=400), "gender": 0, "label": rng.integers(0, 2, 400)})
    with pytest.raises(AssertionError, match="protected"):
        holdout.evaluate(d[:200], d[200:300], d[300:], ["x", "gender"], [], simple=["x"])
    d["x"] = d["label"] + 0.01 * d["x"]
    with pytest.raises(LeakageError):
        holdout.evaluate(d[:200], d[200:300], d[300:], ["x"], [], simple=["x"])


def test_published_model_beats_the_number_of_applications() -> None:
    m = json.loads((OUTPUTS / "usajobs" / "usajobs_summary.json").read_text())["model"]
    assert m["chosen_minus_simple_pr_auc_ci"][0] > 0 and m["train_closed"][1] < m["test_closed"][0]
