"""Fulton County track: every measure against hand-worked examples, and the faults seen in the county's files. Offline."""

from __future__ import annotations

import json
import urllib.parse

import numpy as np
import pandas as pd
import pytest

from pa import fulton, mcg
from pa.config import OUTPUTS


def posts(rows: list[tuple[str, str, int]], dept: str = "330") -> pd.DataFrame:
    """(date, position, people) as cleaned weekly rows."""
    df = pd.DataFrame(rows, columns=["date", "position", "people"])
    return df.assign(date=pd.to_datetime(df["date"]), dept=dept)


def raw_week(day: str, accounts: dict[str, str | None], people: int = 1) -> pd.DataFrame:
    return pd.DataFrame(
        {
            "reportdate": f"{day}T00:00:00.000",
            "posnid": list(accounts),
            "homedeptcd": "330",
            "objcd": pd.Series(list(accounts.values()), dtype="object"),
            "permtemp": "PERM",
            "filledincumbt": str(people),
        }
    )


# ---------------------------------------------------------------- reasons
@pytest.mark.parametrize(
    ("action", "detail", "expected"),
    [
        ("SEPARATION", "RESIGNATION", fulton.RESIGNED),
        ("SEPARATION", "PERSONAL REASONS", fulton.RESIGNED),
        ("SEPARATION", "RETIREMENT", fulton.RETIRED),
        ("DISABILITY RETIREMENT", "DISABILITY RETIREMENT", fulton.RETIRED),
        ("DISMISSED DURING PROBATION", "RESIGNATION", fulton.DISMISSED),
        ("SEPARATION", "JOB ABANDONMENT", fulton.DISMISSED),
        ("SEPARATION", "COMPLETION OF JOB ASSIGNMENT", fulton.ENDED),
        ("SEPARATION", "LACK OF FUNDS", fulton.ENDED),
        ("DECEASED", "DECEASED", fulton.DIED),
        ("DEATH LEAVE PAYOUT", "", fulton.DIED),
        ("GARBAGE", "RESIGNATION", fulton.UNCLEAR),
        ("DECLINED JOB OFFER", "RESIGNATION", fulton.UNCLEAR),
        ("SEPARATION", "OUTSTANDING BALANCE", fulton.UNCLEAR),
        ("", "", fulton.UNCLEAR),
    ],
)
def test_reasons(action, detail, expected) -> None:
    assert fulton.reason(action, detail) == expected


# ---------------------------------------------------------------- broken weekly reports
def test_a_report_without_pay_accounts_is_repaired() -> None:
    raw = pd.concat(
        [
            raw_week("2026-08-03", {"a": "1000", "b": "1018", "c": None, **{f"p{i}": "1000" for i in range(30)}}),
            raw_week("2026-08-10", {"a": None, "b": None, "c": None, "new": None, **{f"p{i}": None for i in range(30)}}),
            raw_week("2026-08-17", {"a": "1018", "b": "1018", "c": None, "new": "1000", **{f"p{i}": "1000" for i in range(30)}}),
        ],
        ignore_index=True,
    )
    fixed, weeks = fulton.restore_accounts(raw)
    assert weeks == ["2026-08-10"]
    mid = fixed[fixed["reportdate"].str.startswith("2026-08-10")].set_index("posnid")["objcd"]
    assert mid["a"] == "1000"  # the report before wins over the one after
    assert mid["b"] == "1018" and mid["new"] == "1000"
    assert pd.isna(mid["c"])  # blank in good reports too, so left as the county leaves it
    others = raw["reportdate"].str.startswith("2026-08-10")
    pd.testing.assert_frame_equal(fixed[~others], raw[~others])
    assert fulton.restore_accounts(raw[~others])[1] == []


def test_a_sudden_drop_in_filled_posts_stops_the_run() -> None:
    raw = pd.concat(
        [
            raw_week("2026-01-05", {str(i): "1000" for i in range(20)}),
            raw_week("2026-01-12", {str(i): "1000" for i in range(17)}),
        ]
    )
    with pytest.raises(fulton.FultonError, match="change by 15% in the report of 2026-01-12"):
        fulton.regular_positions(raw)


def test_only_regular_permanent_posts_count_and_bad_values_stop_the_run() -> None:
    raw = raw_week("2022-01-03", {"a": "1000", "b": "1018", "c": None, "d": "1000", "e": "1000"})
    raw.loc[3, "permtemp"], raw.loc[4, "permtemp"] = "TEMP", None  # blank before March 2023
    assert list(fulton.regular_positions(raw)["position"]) == ["a", "e"]
    raw.loc[0, "filledincumbt"] = "?"
    with pytest.raises(fulton.FultonError, match="unreadable"):
        fulton.regular_positions(raw)


# ---------------------------------------------------------------- monthly counts and the county's own
def test_first_report_of_the_month_counts_and_shared_posts_do_not() -> None:
    p = posts([("2024-01-08", "a", 1), ("2024-01-08", "b", 0), ("2024-01-08", "c", 3), ("2024-01-15", "b", 1)])
    row = fulton.monthly(p).iloc[0]
    assert (row["month"], row["filled"], row["vacant"]) == (pd.Timestamp("2024-01-01"), 1, 1)


def test_reconciliation() -> None:
    counts = pd.DataFrame(
        {"month": pd.to_datetime(["2024-01-01", "2024-02-01"]), "dept": "1", "filled": [100, 98], "vacant": [10, 9]}
    )
    ex = pd.DataFrame({"month": pd.to_datetime(["2024-01-01"] * 3), "dept": "1", "reason": fulton.RESIGNED})
    county = pd.DataFrame(
        {
            "date": ["2024-01-01T00:00:00.000", "2024-02-01T00:00:00.000", "2024-03-01T00:00:00.000"],
            "dept": None,
            "dept_name": "County Overall",
            "permtemp": "Permanent",
            "filled_start": ["100", "100", "0"],  # 0: the county has no figure for that month
            "vacant": ["10", "10", "0"],
            "leavers": ["3", "0", "0"],
        }
    )
    got = fulton.reconcile(counts, ex, county)
    assert (got["filled_months"], got["filled_months_exact"], got["filled_median_gap"], got["filled_largest_gap"]) == (
        2,
        1,
        0.01,
        0.02,
    )
    assert (got["vacant_months_exact"], got["exits_months"], got["exits_months_exact"]) == (1, 3, 3)
    with pytest.raises(fulton.FultonError, match="no month"):
        fulton.reconcile(counts, ex, county.assign(filled_start="0"))


# ---------------------------------------------------------------- vacancies
def test_vacancy_spells_by_hand() -> None:
    weeks = ["2024-01-01", "2024-01-08", "2024-01-15", "2024-01-22", "2024-01-29"]
    p = posts(
        [
            *zip(weeks, ["refilled"] * 5, [1, 0, 0, 1, 1], strict=True),
            *zip(weeks, ["open"] * 5, [1, 1, 1, 0, 0], strict=True),
            *zip(weeks[:3], ["abolished"] * 3, [1, 0, 0], strict=True),
            *zip(weeks, ["always vacant"] * 5, [0, 0, 0, 0, 0], strict=True),
            *zip(weeks, ["start unknown"] * 5, [0, 0, 1, 1, 1], strict=True),
        ]
    )
    v = fulton.vacancies(p).set_index("position")
    assert set(v.index) == {"refilled", "open", "abolished"}
    # vacant from 4.5 January to 18.5 January; the open post from 18.5 to 29 January; the abolished one from 4.5 to 15 January
    assert v["days"].to_dict() == {"refilled": 14.0, "open": 10.5, "abolished": 10.5}
    assert v["refilled"].to_dict() == {"refilled": True, "open": False, "abolished": False}
    assert v["abolished"].to_dict() == {"refilled": False, "open": False, "abolished": True}


def test_a_post_listed_twice_is_vacant_only_if_every_row_is() -> None:
    p = posts([("2024-01-01", "a", 1), ("2024-01-08", "a", 0), ("2024-01-08", "a", 1), ("2024-01-15", "a", 1)])
    assert fulton.vacancies(p).empty


def test_time_to_refill_by_hand() -> None:
    v = pd.DataFrame({"days": [10.0, 15.0, 20.0, 40.0], "refilled": [True, False, True, True]})
    got = fulton.refill(v, (10, 30))
    # after 10 days 3 of 4 are still open; at 20 days 1 of the 2 still followed is filled: 0.75 x 0.5 = 0.375 open
    assert got["refilled_10d"][0] == 0.25 and got["refilled_30d"][0] == 0.625 and got["median_days"] == 20
    assert got["refilled_30d"][1] < 0.625 < got["refilled_30d"][2]
    assert fulton.refill(v.assign(refilled=[True, False, False, False]), (10,))["median_days"] is None


# ---------------------------------------------------------------- department outlook
def _history(rates: dict[str, float], size: int = 200, months: int = 48, seed: int = 1) -> tuple[pd.DataFrame, pd.DataFrame]:
    rng = np.random.default_rng(seed)
    when = pd.date_range("2022-01-01", periods=months, freq="MS")
    counts = pd.DataFrame([(m, d, size, 10) for m in when for d in rates], columns=["month", "dept", "filled", "vacant"])
    ex = [(m, d, fulton.RESIGNED) for m in when for d, r in rates.items() for _ in range(rng.poisson(size * r / 12))]
    return counts, pd.DataFrame(ex, columns=["month", "dept", "reason"])


def test_expected_resignations_by_hand_and_from_the_past_only() -> None:
    counts, _ = _history({"a": 0, "b": 0}, size=100)
    ex = pd.DataFrame({"month": pd.to_datetime(["2022-03-01"] * 30), "dept": ["a"] * 24 + ["b"] * 6, "reason": fulton.RESIGNED})
    origin = pd.Timestamp("2023-01-01")
    d = fulton.expected(counts, ex, origin)
    assert d["county_rate"].tolist() == pytest.approx([7.5, 7.5])  # 30 exits / 200 people x 100 people x half a year
    assert d["own_past_rate"].tolist() == pytest.approx([12.0, 3.0])
    assert 7.5 < d["blend"]["a"] < 12 and 3 < d["blend"]["b"] < 7.5
    later = pd.concat([ex, pd.DataFrame({"month": [origin] * 50, "dept": "b", "reason": fulton.RESIGNED})])
    pd.testing.assert_frame_equal(fulton.expected(counts, later, origin), d)


def test_department_backtest_finds_planted_differences_only_where_planted() -> None:
    end = pd.Timestamp("2026-01-01")
    counts, ex = _history({f"d{i}": 0.05 if i % 2 else 0.30 for i in range(20)})
    planted, outlook = fulton.department_risk(counts[counts["month"] < end], ex, end)
    assert planted["blend_minus_county_deviance"][2] < 0 and planted["rank_correlation"]["blend"] > 0.6
    assert outlook["relative_to_county"]["d0"] > 1.2 and outlook["relative_to_county"]["d1"] < 0.8
    assert planted["actual_total"] == sum(
        ((ex["month"] >= o) & (ex["month"] < o + 6 * fulton.MONTH)).sum() for o in pd.to_datetime(planted["half_years"])
    )
    counts, ex = _history({f"d{i}": 0.15 for i in range(20)}, seed=2)
    same, outlook = fulton.department_risk(counts, ex, end)
    assert same["mean_poisson_deviance"]["own_past_rate"] > same["mean_poisson_deviance"]["blend"]
    assert outlook["relative_to_county"].between(0.8, 1.2).all()


# ---------------------------------------------------------------- published tables
def test_small_counts_are_hidden_in_both_tables() -> None:
    end = pd.Timestamp("2024-01-01")
    counts = pd.DataFrame(
        [
            (m, d, n, 4)
            for m in pd.date_range("2022-01-01", end, freq="MS")
            for d, n in (("a", 200), ("b", 60), ("c", 40), ("d", 5))
        ],
        columns=["month", "dept", "filled", "vacant"],
    )
    n = {("a", fulton.RESIGNED): 40, ("b", fulton.RETIRED): 12, ("c", fulton.DIED): 3}
    ex = pd.DataFrame(
        [(pd.Timestamp("2023-05-01"), d, r) for (d, r), k in n.items() for _ in range(k)], columns=["month", "dept", "reason"]
    )
    r = fulton.reasons_by_year(ex, counts, end).set_index("reason")["exits"]
    assert r[fulton.RESIGNED] == 40 and pd.isna(r[fulton.DIED]) and pd.isna(r[fulton.RETIRED])  # or 55 - 52 = 3
    assert r[fulton.DISMISSED] == 0
    outlook = pd.DataFrame({"relative_to_county": {"a": 1.5, "b": 1.0, "c": 0.5}})
    v = pd.DataFrame({"dept": ["a"] * 10, "days": [30.0] * 10, "refilled": True})
    t = fulton.departments(counts, ex, v, outlook, {"a": "Sheriff"}, end).set_index("department")
    assert list(t.index) == ["Sheriff", "b", "c"]  # d has 5 people
    assert (
        t["exits_12m"]["Sheriff"] == 40 and t["exits_12m"][["b", "c"]].isna().all() and t["turnover_12m"][["b", "c"]].isna().all()
    )
    assert t["turnover_12m"]["Sheriff"] == 0.2 and t["median_days_to_refill"]["Sheriff"] == 30
    assert t["resignation_outlook"]["Sheriff"] == "Higher" and t["resignation_outlook"]["b"] == "About the same"
    assert t["resignation_outlook"]["c"] is None  # under 50 filled posts


# ---------------------------------------------------------------- download and the whole run
def test_fetch_checks_row_counts_and_keeps_finished_years(monkeypatch, tmp_path) -> None:
    from datetime import date

    state = {"count": 2, "downloads": []}
    header = {
        fulton.POSITIONS: fulton.POSITION_COLUMNS,
        fulton.SEPARATIONS: fulton.SEPARATION_COLUMNS,
        fulton.METRICS: fulton.METRIC_COLUMNS,
    }

    def fake(url: str) -> bytes:
        soql = urllib.parse.parse_qs(urllib.parse.urlsplit(url).query)["$query"][0]
        if "count(*)" in soql:
            return f"n\n{state['count']}\n".encode()
        cols = header[url.split("/resource/")[1].split(".csv")[0]]
        state["downloads"].append(url)
        return "\n".join([",".join(cols)] + [",".join(["1"] * len(cols))] * 2).encode()

    monkeypatch.setattr(fulton, "_get", fake)
    fulton.fetch(tmp_path, today=date(2022, 5, 1))
    assert len(state["downloads"]) == 4  # 2021, 2022, separations, metrics
    fulton.fetch(tmp_path, today=date(2022, 5, 1))
    assert len(state["downloads"]) == 6  # only the two small files again
    assert not [u for u in state["downloads"] if "salary" in u or "hire" in u or "title" in u]
    state["count"] = 3
    with pytest.raises(fulton.FultonError, match="got 2 rows, portal reports 3"):
        fulton.fetch(tmp_path, today=date(2022, 5, 1))
    monkeypatch.setattr(fulton, "_get", lambda url: (_ for _ in ()).throw(mcg.MCGError("down")))
    with pytest.raises(fulton.FultonError, match="down"):
        fulton.fetch(tmp_path, today=date(2022, 5, 1))
    with pytest.raises(fulton.FultonError, match="no cached"):
        fulton.run(download=False, base=tmp_path / "empty", out=tmp_path)


@pytest.fixture(scope="module")
def county(tmp_path_factory):
    """A small made-up county as the portal would send it: 50 months, one report a month, three departments."""
    base = tmp_path_factory.mktemp("fulton")
    rng = np.random.default_rng(3)
    rows, left, own = [], [], []
    people = np.ones(400, dtype=int)
    dept = np.array(["1"] * 200 + ["2"] * 150 + ["3"] * 50)
    for m in pd.date_range("2022-01-01", periods=50, freq="MS"):
        day = f"{m:%Y-%m}-03T00:00:00.000"
        rows += [(day, f"p{i}", dept[i], "1000", "PERM", str(people[i])) for i in range(400)]
        out = (people == 1) & (rng.random(400) < 0.015)
        own.append(
            (f"{m:%Y-%m-%d}T00:00:00.000", None, "County Overall", "Permanent", people.sum(), (people == 0).sum(), out.sum())
        )
        left += [(day, "P", "SEPARATION", "RESIGNATION", dept[i]) for i in np.flatnonzero(out)]
        people = np.where(out, 0, np.where((people == 0) & (rng.random(400) < 0.4), 1, people))
    own.append(("2022-01-01T00:00:00.000", "1", "SHERIFF'S OFFICE", "Permanent", 200, 0, 0))
    pd.DataFrame(rows, columns=fulton.POSITION_COLUMNS).to_parquet(base / "positions_2022.parquet")
    pd.DataFrame(left, columns=fulton.SEPARATION_COLUMNS).to_parquet(base / "separations.parquet")
    pd.DataFrame(own, columns=fulton.METRIC_COLUMNS).astype({"filled_start": str, "vacant": str, "leavers": str}).to_parquet(
        base / "metrics.parquet"
    )
    return base


def test_whole_run_publishes_and_a_mismatch_publishes_nothing(county, tmp_path) -> None:
    out = tmp_path / "out"
    s = fulton.run(download=False, base=county, out=out)
    assert s["reconciliation"]["filled_months_exact"] == s["reconciliation"]["exits_months_exact"] == 50
    assert s["forecast"]["series"] == 3  # the county and its two departments that never fall under 100
    assert "Sheriff's Office" in set(pd.read_parquet(out / "fulton_departments.parquet")["department"])
    assert json.loads((out / "fulton_summary.json").read_text())["reports_repaired"] == []
    before = {f.name: f.read_bytes() for f in out.iterdir()}
    left = pd.read_parquet(county / "separations.parquet")
    broken = tmp_path / "broken"
    broken.mkdir()
    for f in county.iterdir():
        (broken / f.name).write_bytes(f.read_bytes())
    left.iloc[::2].to_parquet(broken / "separations.parquet")
    with pytest.raises(fulton.FultonError, match="no longer match"):
        fulton.run(download=False, base=broken, out=out)
    left.drop(columns="dept").to_parquet(broken / "separations.parquet")
    with pytest.raises(fulton.FultonError, match="missing columns"):
        fulton.run(download=False, base=broken, out=out)
    assert {f.name: f.read_bytes() for f in out.iterdir()} == before


def test_published_results_still_reconcile() -> None:
    s = json.loads((OUTPUTS / "fulton" / "fulton_summary.json").read_text())
    r = s["reconciliation"]
    assert r["exits_months_exact"] == r["exits_months"] >= 60
    assert max(r["filled_median_gap"], r["vacant_median_gap"], r["exits_median_gap"]) <= fulton.MAX_GAP
