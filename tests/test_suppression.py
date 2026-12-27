"""No published file shows, or lets anyone work out, a count of 1 to 9 people."""

from __future__ import annotations

import json
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd
import pytest

from pa import mcg
from pa.config import MIN_CELL, ROOT
from pa.models.attrition import _calibration, _metrics
from pa.models.fairness import group_table, published_gap
from pa.suppress import blank_small, is_small, round_base, small_parts, small_rates, suppress_counts

# whole numbers that do not count people
NOT_PEOPLE = {
    "month_of_year", "job_level", "decile", "train_snapshots", "test_snapshots", "snapshots", "horizon_months", "seed", "seeds",
    "team_periods", "driver_signs_right", "driver_cis_covering", "grades_ci_excludes_zero", "grades", "grades_reported",
    "grades_suppressed", "ets_beats_naive_units", "units", "origins", "ambiguous_series", "failing_rows", "suppressed", "reported",
    "fit_snapshots", "validation_snapshots", "pay_covered", "pay_reported", "vacant", "series",
    "teams", "teams_compared", "teams_outside_range",
}  # fmt: skip
# published rate -> the published number of people it is a share of
RATES = {
    "source_quality": [("retention_90d", "hires_observed_90d"), ("retention_1y", "hires_observed_1y")],
    "retention_by_source": [("retained_12m", "hires"), ("retained_24m", "hires")],
    "promotion_rates": [("promotion_rate", "eligible")],
    "funnel_by_source": [("offer_acceptance", "offered"), ("application_to_hire", "applications")],
    "fairness_groups": [("observed_rate", "n"), ("flag_rate", "n")],
    "marin_fairness_groups": [("observed_rate", "n"), ("flag_rate", "n")],
    "opm_segments": [("quit_rate", "avg_headcount"), ("separation_rate", "avg_headcount")],
}


def _small(s: pd.Series) -> pd.Series:
    return s.round().between(1, MIN_CELL - 1)


def _whole(x: Any, name: str = "") -> Iterator[tuple[str, int]]:
    if isinstance(x, dict):
        for k, v in x.items():
            yield from _whole(v, k if not k.isdigit() else name)
    elif isinstance(x, list):
        for v in x:
            yield from _whole(v, name)
    elif isinstance(x, int) and not isinstance(x, bool):
        yield name, x


def small_counts(outputs: Path, powerbi: Path) -> list[str]:
    found = []
    for f in [*outputs.rglob("*.parquet"), *powerbi.glob("*.csv")]:
        df = pd.read_parquet(f) if f.suffix == ".parquet" else pd.read_csv(f)
        for c in df.select_dtypes("number").columns:
            v = df[c].astype("float64").dropna()
            if c not in NOT_PEOPLE and (v == v.round()).all() and _small(v).any():
                found.append(f"{f.name}: {c}")
        for rate, base in RATES.get(f.stem, []):
            if rate in df:
                n, k = df[base].astype("float64"), df[rate].astype("float64") * df[base].astype("float64")
                if (_small(k) | _small(n - k)).any():
                    found.append(f"{f.name}: {rate} x {base}")
    for f in outputs.rglob("*.json"):
        if f.name == "manifest.json":
            continue  # settings, versions and hashes; no result
        found += [f"{f.name}: {k}" for k, v in _whole(json.loads(f.read_text())) if 1 <= v < MIN_CELL and k not in NOT_PEOPLE]
    return found


def test_committed_outputs_hold_no_small_count() -> None:
    assert small_counts(ROOT / "data" / "outputs", ROOT / "data" / "powerbi") == []


def test_a_small_company_holds_no_small_count(pipeline) -> None:
    paths, _ = pipeline  # 1,500 people, so far more groups are small than in the published run
    assert small_counts(paths.outputs, paths.powerbi) == []


def test_the_check_itself_finds_planted_counts(tmp_path) -> None:
    pd.DataFrame({"source": ["a", "b"], "eligible": [100, 200], "promotion_rate": [0.05, 0.5]}).to_parquet(
        tmp_path / "promotion_rates.parquet"
    )
    pd.DataFrame({"leavers": [3, 40]}).to_csv(tmp_path / "x.csv")
    (tmp_path / "y.json").write_text('{"unknown": {"2013": 3}}')
    found = small_counts(tmp_path, tmp_path)
    assert (
        "promotion_rates.parquet: promotion_rate x eligible" in found and "x.csv: leavers" in found and "y.json: unknown" in found
    )


def test_kpi_rates_hide_counts_the_true_base_gives_away(pipeline) -> None:
    import duckdb

    paths, _ = pipeline
    k = pd.read_parquet(paths.outputs / "kpi_unit_month.parquet")
    assert (k["base"].dropna() % 10 == 0).all()
    con = duckdb.connect(str(paths.warehouse), read_only=True)
    try:
        true = con.execute("""SELECT month, business_unit, count(*) FILTER (WHERE active_end) hc,
                                     count(*) FILTER (WHERE exited_in_month AND exit_type = 'Voluntary') vol
                              FROM fct_employee_month GROUP BY ALL ORDER BY 2, 1""").df()
    finally:
        con.close()
    true["month"] = pd.to_datetime(true["month"])
    true["vol12"] = true.groupby("business_unit")["vol"].transform(lambda s: s.rolling(12).sum())
    shown = k[(k["kpi"] == "voluntary_attrition_12m") & k["value"].notna()].merge(true, on=["month", "business_unit"])
    assert len(shown) and not _small(shown["vol12"]).any()


def test_rate_reveals_count() -> None:
    rate, base = pd.Series([9 / 147, 0.0, 0.95, 0.5, 1.0]), pd.Series([147, 147, 100, 100, 100])
    assert small_rates(rate, base).tolist() == [True, False, True, False, False]
    both = small_rates(rate, base, [pd.Series([0, 0, 1, 1, 1])])
    assert both.tolist() == [True, True, True, True, False]  # one hidden rate alone would follow from the total


def test_hidden_groups_never_add_up_to_a_small_count() -> None:
    rng = np.random.default_rng(11)
    for _ in range(300):
        k = int(rng.integers(2, 9))
        n = pd.Series(rng.choice([0, 0, 2, 5, 8, 12, 30, 80], k))
        base = n + pd.Series(rng.choice([0, 3, 12, 60], k)) + 1
        hidden = suppress_counts(pd.DataFrame({"g": 0, "n": n}), ["n"], ["g"])["n"].isna()
        rate_hidden = small_rates(n / base, base, [pd.Series(0, index=n.index)])
        for side, h in ((n, hidden), (n, rate_hidden), (base - n, rate_hidden)):
            if h.any() and (side[~h] > 0).any():  # something was left that could have been hidden
                assert side[h].sum() >= MIN_CELL and h.sum() > 1, (side.tolist(), h.tolist())


def test_hidden_team_counts_add_up_to_enough_people(pipeline) -> None:
    import duckdb

    from pa.powerbi import UNIT_YEAR

    paths, _ = pipeline
    con = duckdb.connect(str(paths.warehouse), read_only=True)
    try:
        true = con.execute(UNIT_YEAR).df()
    finally:
        con.close()
    shown = pd.read_csv(paths.powerbi / "fct_unit_year.csv", parse_dates=["month"])
    both = true.assign(month=pd.to_datetime(true["month"])).merge(shown, on=["month", "org_unit"], suffixes=("", "_shown"))
    assert len(both) == len(true)
    for col in ("hires", "voluntary_exits", "regretted_exits"):
        blank = both[f"{col}_shown"].isna()
        left = both[~blank & (both[col] > 0)].groupby(["month", "business_unit"]).size()
        total = both[blank].groupby(["month", "business_unit"])[col].sum()
        assert (total[total.index.isin(left.index)].replace(0, MIN_CELL) >= MIN_CELL).all()


def test_parts_of_a_total() -> None:
    d = pd.DataFrame({"g": [0, 1, 2, 3], "sep": [60, 60, 5, 40], "quit": [30, 28, 2, 40], "ret": [30, 27, 3, 0]})
    h = small_parts(d, "sep", ["quit", "ret"], ["g"])
    assert not h.loc[0].any()
    assert h.loc[1].tolist() == [False, False, True]  # 60 - 28 - 27 = 5 others, so a second figure goes
    assert h.loc[2].all() and not h.loc[3].any()


def test_helpers() -> None:
    assert is_small(1) and is_small(9) and not is_small(0) and not is_small(10)
    assert round_base(pd.Series([4, 10, 147, np.nan])).tolist()[1:3] == [10, 150]
    assert round_base(pd.Series([4.0])).isna().all()
    assert blank_small({"a": 3, "b": {"c": 0, "d": 12}, "e": True, "f": 0.5}) == {
        "a": None,
        "b": {"c": 0, "d": 12},
        "e": True,
        "f": 0.5,
    }


def _scored(n: int, exits: int, flags: int, caught: int, g: str) -> pd.DataFrame:
    label = np.r_[np.ones(exits), np.zeros(n - exits)]
    flag = np.r_[np.ones(caught), np.zeros(exits - caught), np.ones(flags - caught), np.zeros(n - exits - flags + caught)]
    return pd.DataFrame({"label": label.astype(int), "p": np.where(flag == 1, 0.9, 0.1), "gender": g})


def test_fairness_table_hides_small_counts() -> None:
    d = pd.concat([_scored(400, 60, 45, 15, "Female"), _scored(400, 50, 35, 12, "Male"), _scored(100, 5, 10, 3, "Other")])
    # 90 of 900 people carry a high score: the top tenth, which is what gets flagged
    t = group_table(d, "gender").set_index("group")
    assert t.loc["Other", ["observed_rate", "recall", "precision", "calibration_ratio"]].isna().all()
    assert t["observed_rate"].isna().sum() == 2  # the overall rate is published, so a second group is hidden
    assert t.loc["Female", "flag_rate"] == pytest.approx(45 / 400)
    shown = group_table(d[d["gender"] != "Other"], "gender")
    assert published_gap(shown, (0.03, -0.1, 0.2), "Female", "Male", "recall") == [0.03, -0.1, 0.2]
    assert published_gap(t.reset_index(), (0.03, -0.1, 0.2), "Female", "Other", "recall") is None


def test_model_metrics_hide_small_counts() -> None:
    y, p = np.r_[np.ones(30), np.zeros(170)].astype(int), np.linspace(1, 0, 200)
    assert _metrics(y, p)["recall_at_capacity"] == pytest.approx(20 / 30)
    assert _metrics(np.r_[np.ones(5), np.zeros(195)].astype(int), p)["recall_at_capacity"] is None
    bins = _calibration(np.r_[np.ones(25), np.zeros(175)].astype(int), p)
    assert sum(b["observed"] is None for b in bins) != 1  # 20 of 20, 5 of 20, then none


def test_montgomery_record_counts_are_hidden(tmp_path) -> None:
    rng = np.random.default_rng(0)
    d = pd.DataFrame({"gender": ["F", "M"] * 60, "grade": "G1", "department": ["A", "B", "A", "A"] * 30, "division": "x",
                      "base_salary": rng.normal(60_000, 5_000, 120).round()})  # fmt: skip
    for c in set(mcg.REQUIRED) - set(d.columns):
        d[c] = "x"
    d.loc[:2, "gender"] = "U"
    d.to_csv(tmp_path / "salaries_2024.csv", index=False)
    s = mcg.run(download=False, base=tmp_path, out=tmp_path / "out")
    assert s["data_quality"][2024]["gender_not_f_or_m"] is None and s["data_quality"][2024]["no_grade"] == 0
