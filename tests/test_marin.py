"""Marin County attrition track, tested offline on small files shaped like the portal's exports."""

from __future__ import annotations

import json
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from pa import marin
from pa.config import MIN_CELL
from pa.models.leakage import LeakageError

OLD, NEW = marin.PERIODS


def _file(period: marin.Period, years: range, last: str, seed: int) -> pd.DataFrame:
    """A workforce where people in their first two years resign far more often; every exit is recorded."""
    rng = np.random.default_rng(seed)
    end = pd.Timestamp(last)
    rows = []
    for pid in range(1500):
        hire = pd.Timestamp(f"{years[0] - 4}-01-01") + pd.Timedelta(days=int(rng.integers(0, 365 * (len(years) + 3))))
        attrs = {
            "pid": str(pid),
            "hire_date": hire,
            "gender": rng.choice(["F", "M"]),
            "ethnicity": rng.choice(["A", "B"]),
            "age_range": rng.choice(list(marin.AGE_BANDS)),
            **{c: rng.choice(["x", "y", "z"]) for c in period.categorical},
        }
        leave, reason = None, None
        for year in range(hire.year, end.year + 1):
            if rng.random() < (0.20 if year - hire.year < 2 else 0.04):
                day = pd.Timestamp(f"{year}-01-01") + pd.Timedelta(days=int(rng.integers(0, 330)))
                if day > hire:
                    leave, reason = day, rng.choice(["Voluntary-Personal", "Voluntary-Retirement"], p=[0.8, 0.2])
                    break
        for t in [pd.Timestamp(f"{y}-12-31") for y in years if pd.Timestamp(f"{y}-12-31") < end] + [end]:
            if hire > t or (leave is not None and leave <= t - pd.DateOffset(years=1)):
                continue
            gone = leave is not None and leave <= t
            rows.append(
                {**attrs, "snapshot": t, "active": "No" if gone else period.active, "termination_date": leave if gone else None,
                 "termination_reason": reason if gone else None, "promotion_date": None}
            )  # fmt: skip
    df = pd.DataFrame(rows)
    return df.rename(columns={v: k for k, v in period.columns.items()})[list(period.columns)]


@pytest.fixture(scope="module")
def marin_run(tmp_path_factory: pytest.TempPathFactory) -> tuple[Path, dict[str, object]]:
    base = tmp_path_factory.mktemp("marin")
    _file(OLD, range(2013, 2021), "2020-12-31", 1).to_csv(base / f"{OLD.dataset}.csv", index=False)
    _file(NEW, range(2022, 2027), "2026-11-30", 2).to_csv(base / f"{NEW.dataset}.csv", index=False)
    out = base / "out"
    return out, marin.run(download=False, base=base, out=out)


def _people(rows: list[tuple[str, str, str, str, str | None, str | None]]) -> pd.DataFrame:
    df = pd.DataFrame(rows, columns=["pid", "snapshot", "active", "hire_date", "termination_date", "termination_reason"])
    for c in ("snapshot", "hire_date", "termination_date"):
        df[c] = pd.to_datetime(df[c])
    return df.assign(promotion_date=pd.NaT, gender="F", ethnicity="A", age_range="25 to 34", department="x",
                     eeo_class="x", is_management="No")  # fmt: skip


def test_labels_match_hand_computation() -> None:
    q, r = "VOLUNTARY TERM - OTHER EM", "VOLUNTARY TERM - RETIREME"
    d = _people([
        ("stay", "2022-12-31", "Yes", "2020-12-31", None, None), ("stay", "2023-12-31", "Yes", "2020-12-31", None, None),
        ("quit", "2022-12-31", "Yes", "2020-01-01", "2023-05-01", q),  # future exit already on the active row
        ("quit", "2023-12-31", "No", "2020-01-01", "2023-05-01", q),
        ("retire", "2022-12-31", "Yes", "2000-01-01", None, None), ("retire", "2023-12-31", "No", "2000-01-01", "2023-05-01", r),
        ("lost", "2022-12-31", "Yes", "2020-01-01", None, None),  # vanishes with no exit record
        ("stale", "2022-12-31", "Yes", "2020-01-01", "2022-03-01", q), ("stale", "2023-12-31", "Yes", "2020-01-01", "2022-03-01", q),
        ("rehired", "2022-12-31", "Yes", "2022-06-01", "2022-03-01", q), ("rehired", "2023-12-31", "Yes", "2022-06-01", None, None),
    ])  # fmt: skip
    snap, quality = marin.panel(d, NEW)
    assert snap.set_index("pid")["kind"].to_dict() == {
        "stay": "stayed", "quit": "voluntary", "retire": "retirement", "rehired": "stayed"}  # fmt: skip
    assert snap.set_index("pid")["label"].to_dict() == {"stay": 0, "quit": 1, "retire": 0, "rehired": 0}
    assert set(snap["year"]) == {2022}  # 2023 has no 12-month follow-up yet
    assert quality["outcome_unknown_excluded"] == {"2022": 1}
    assert quality["active_rows_carrying_a_future_termination_date"] == 1
    assert quality["active_rows_after_a_recorded_exit_excluded"] == 2
    assert not {"termination_date", "termination_reason"} & set(snap.columns)
    assert snap.set_index("pid").loc["stay", "tenure_years"] == pytest.approx(2.0, abs=0.01)


def test_no_protected_or_termination_feature() -> None:
    for p in marin.PERIODS:
        assert not marin.PROTECTED & set(p.features)
        assert not any("terminat" in f or "exit" in f for f in p.features)


def test_training_labels_close_before_the_test_starts(marin_run) -> None:
    _, summary = marin_run
    for p in marin.PERIODS:
        m = summary["periods"][p.name]["attrition"]
        assert max(m["train_snapshots"]) + 1 <= min(m["test_snapshots"])
    assert summary["periods"][NEW.name]["attrition"]["test_snapshots"] == [2024]  # 2025's follow-up is one month short


def test_model_finds_the_planted_tenure_effect(marin_run) -> None:
    _, summary = marin_run
    m = summary["periods"][OLD.name]["attrition"]
    assert m["pr_auc_ci"]["tenure_only_logistic"][0] > m["models"]["base_rate"]["pr_auc"]
    json.dumps(summary)


def test_published_tables_are_aggregate_and_suppressed(marin_run) -> None:
    out, _ = marin_run
    dept = pd.read_parquet(out / "marin_departments.parquet")
    groups = pd.read_parquet(out / "marin_fairness_groups.parquet")
    assert "pid" not in dept.columns and "pid" not in groups.columns
    assert not (dept["people"] < MIN_CELL).any() and not (dept["observed_exits"] < MIN_CELL).any()
    assert groups.loc[~groups["enough_exits"], ["recall", "observed_rate"]].isna().all(axis=None)


def test_small_departments_are_suppressed() -> None:
    t = pd.DataFrame({"department": ["big"] * 40 + ["mid"] * 40 + ["tiny"] * 3 + ["next"] * 40, "pid": [str(i) for i in range(123)], "p": 0.5,
                      "label": [1] * 20 + [0] * 20 + [1] * 4 + [0] * 36 + [1] * 3 + [1] * 12 + [0] * 28})  # fmt: skip
    d = marin.by_department(t)[0].set_index("department")
    assert d.loc["big", "observed_exits"] == 20 and pd.isna(d.loc["mid", "observed_exits"])
    assert pd.isna(d.loc["next", "observed_exits"])  # the total is public, and 4 + 3 hidden exits are still under 10
    assert d.loc["tiny"].isna().all()


def test_leaky_feature_stops_the_model() -> None:
    n = 400
    y = np.tile([1, 0, 0, 0], n // 4)
    snap = pd.DataFrame({"pid": [str(i) for i in range(n)], "year": [2022] * 200 + [2024] * 200, "label": y, "promoted_12m": y,
                         "tenure_years": np.random.default_rng(0).random(n)})  # fmt: skip
    for c in NEW.categorical:
        snap[c] = pd.Categorical(["x"] * n)
    with pytest.raises(LeakageError, match="promoted_12m"):
        marin.model(snap, NEW)


def test_schema_contract(tmp_path: Path) -> None:
    pd.DataFrame({"pointintime": ["2022-12-31"]}).to_csv(tmp_path / "x.csv")
    with pytest.raises(marin.MarinError, match="maskedemployeenumber"):
        marin.load(tmp_path / "x.csv", NEW)
