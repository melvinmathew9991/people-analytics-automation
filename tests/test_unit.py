"""Fast unit tests: pseudonymisation, identifier guard, schema contract, suppression, leakage screen."""

from __future__ import annotations

from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from pa import ingest
from pa.models import attrition, forecast, leakage, pay_equity
from pa.models.common import FEATURES, PROTECTED_COLUMNS
from pa.models.fairness import gap_ci
from pa.suppress import is_safe, suppress, suppress_counts


def test_pseudonym_is_deterministic_and_keyed() -> None:
    a = ingest.pseudonym(b"k1", "W000123")
    assert a == ingest.pseudonym(b"k1", "W000123")
    assert a != ingest.pseudonym(b"k2", "W000123")
    assert len(a) == 16 and ingest.pseudonym(b"k1", None) is None


@pytest.mark.parametrize(
    "frame",
    [
        pd.DataFrame({"pid": ["W000001"]}),
        pd.DataFrame({"note": ["reach me at a.person@example.com"]}),
        pd.DataFrame({"Work_Email": ["x"]}),
    ],
)
def test_identifier_guard_rejects(frame: pd.DataFrame) -> None:
    with pytest.raises(AssertionError):
        ingest.assert_no_identifiers(frame, "test")


def test_identifier_guard_accepts_pseudonyms() -> None:
    ingest.assert_no_identifiers(pd.DataFrame({"pid": [ingest.pseudonym(b"k", "W000001")]}), "test")


def test_schema_contract_reports_bad_rows() -> None:
    good = pd.read_csv(
        Path(__file__).with_name("fixtures") / "perf_reviews.csv", dtype=str, keep_default_na=False, na_values=[""]
    )
    bad = good.copy()
    bad.loc[0, "Rating"] = "7"
    bad.loc[1, "Review_Date"] = "not a date"
    _, issues = ingest.validate(bad, "perf_reviews.csv")
    assert {i["line"] for i in issues} == {2, 3}
    _, none = ingest.validate(good, "perf_reviews.csv")
    assert none == []


def test_suppression_blanks_small_groups() -> None:
    df = pd.DataFrame({"n": [3, 10, 50], "rate": [0.5, 0.2, 0.1]})
    out = suppress(df, "n", ["rate"])
    assert out["rate"].isna().tolist() == [True, False, False]
    assert out["suppressed"].tolist() == [True, False, False]
    assert is_safe(out, "n", ["rate"]) and not is_safe(df, "n", ["rate"])


def test_a_single_hidden_count_cannot_be_worked_out_from_the_total() -> None:
    df = pd.DataFrame({"bu": list("aaabbbcc"), "n": [4, 12, 30, 3, 5, 40, 0, 25]})
    out = suppress_counts(df, ["n"], ["bu"])["n"]
    assert out.isna().tolist() == [True, True, False, True, True, True, False, False]  # 3 + 5 is still 8, so the 40 goes too
    tied = pd.DataFrame({"bu": "a", "n": [4, 12, 12, 30]})
    assert suppress_counts(tied, ["n"], ["bu"])["n"].isna().tolist() == [True, True, True, False]  # whatever the row order
    assert out[6] == 0  # zero is shown
    zeros = pd.DataFrame({"bu": "a", "n": [3, 0, 0, 12, 40]})
    assert suppress_counts(zeros, ["n"], ["bu"])["n"].isna().tolist() == [True, False, False, True, False]  # 3 + 0 + 0 is still 3
    several = pd.DataFrame({"bu": "a", "n": [3, 4, 15, 40]})
    assert suppress_counts(several, ["n"], ["bu"])["n"].isna().tolist() == [True, True, True, False]  # 3 + 4 is still 7
    alone = pd.DataFrame({"bu": "a", "n": [3, 0, 0]})
    assert suppress_counts(alone, ["n"], ["bu"])["n"].isna().all()  # nothing else to hide: at least not whose count it is


def test_team_validation_recovers_known_risk() -> None:
    """Teams with three times the risk must come out high, with a ratio near three; shuffled scores must not."""
    rng = np.random.default_rng(0)
    n_teams, size = 40, 300
    frame = pd.DataFrame(
        {"month_idx": np.repeat([42, 45, 48], n_teams * size), "team": np.tile(np.repeat(np.arange(n_teams), size), 3)}
    )
    frame["org_unit"] = "T" + frame["team"].astype(str)
    frame["p"] = np.where(frame["team"] < 10, 0.15, 0.05)
    frame["label"] = (rng.random(len(frame)) < frame["p"]).astype(int)
    train = frame[frame["month_idx"] == 42].assign(month_idx=36)
    v = attrition.team_validation(train, frame)
    assert v["snapshots"] == [42, 48]  # 45 overlaps the exits counted from 42
    assert v["high_over_normal"] == pytest.approx(3.0, rel=0.15)
    lo, hi = v["high_over_normal_ci"]
    assert lo < 3.0 < hi and v["bands"]["high"]["team_periods"] == 20
    mixed = frame.assign(p=frame["team"].map(dict(enumerate(rng.permutation([0.15] * 10 + [0.05] * 30)))))
    assert attrition.team_validation(train, mixed)["high_over_normal"] < 2.0


def test_leakage_screen_catches_planted_leak() -> None:
    rng = np.random.default_rng(0)
    y = pd.Series(rng.random(5_000) < 0.07).astype(int)
    X = pd.DataFrame({"noise": rng.normal(size=5_000), "leak": y + rng.normal(scale=0.1, size=5_000)})
    with pytest.raises(leakage.LeakageError, match="leak"):
        leakage.screen(X, y)
    assert leakage.screen(X[["noise"]], y)["noise"] < 0.1


def test_no_protected_attribute_is_a_feature() -> None:
    assert not PROTECTED_COLUMNS & set(FEATURES)


def test_issue_counts_cover_every_issue() -> None:
    issues = [{"file": "a.csv", "problem": "wrong type"}] * 700 + [{"file": "b.csv", "problem": "duplicate key"}] * 3
    assert ingest.count_issues(issues) == {"a.csv: wrong type": 700, "b.csv: duplicate key": 3}


def test_forecast_skips_flat_series() -> None:
    months = pd.date_range("2020-01-01", periods=48, freq="MS")
    df = pd.DataFrame(
        {
            "month": list(months) * 2,
            "business_unit": ["Flat"] * 48 + ["Moving"] * 48,
            "headcount": [100.0] * 48 + list(100 + np.arange(48.0)),
        }
    )
    ev = forecast.evaluate(df)
    assert set(ev["business_unit"]) == {"Moving"}
    assert np.isfinite(ev["mase"]).all()


def test_pay_equity_ci_finite_with_one_missing_rating() -> None:
    rng = np.random.default_rng(1)
    n = 60
    pop = pd.DataFrame(
        {
            "pid": [f"p{i}" for i in range(n)],
            "category": "Sales|6",
            "country": rng.choice(["DE", "GB"], n),
            "pay_eur": rng.lognormal(11, 0.1, n),
            "tenure_years": rng.uniform(0, 10, n),
            "rating": [None] + list(rng.integers(1, 6, n - 1).astype(float)),
        }
    )
    prot = pd.DataFrame({"pid": pop["pid"], "gender": ["Female"] * 20 + ["Male"] * 40})
    row = pay_equity.analyse(pop, prot).iloc[0]
    assert np.isfinite([row["adjusted_ci_low_pct"], row["adjusted_ci_high_pct"]]).all()


def test_fairness_gap_interval_has_the_right_width() -> None:
    """One row per person, so the interval must match the textbook standard error of a difference in rates."""
    n = 4_000
    rng = np.random.default_rng(0)
    d = pd.DataFrame({"pid": np.arange(n), "p": rng.random(n), "label": 1, "g": np.where(np.arange(n) % 2, "a", "b")})
    _, lo, hi = gap_ci(d, "g", "a", "b", "flag_rate")
    expected = 2 * 1.96 * np.sqrt(2 * 0.1 * 0.9 / (n / 2))
    assert (hi - lo) == pytest.approx(expected, rel=0.15)
