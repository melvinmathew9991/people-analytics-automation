"""Montgomery County pay-equity track, tested offline on small CSVs shaped like the portal's exports."""

from __future__ import annotations

import json
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from pa import mcg
from pa.models.pay_equity import gap_estimate


def _year(rng: np.random.Generator, gap: float, n: int = 400) -> pd.DataFrame:
    """Grade 20 carries a planted gap; grade 30 has none; grade 40 has too few women to report."""
    rows = []
    for grade, mid, size, women_share, g in (
        ("20", 80_000, n, 0.5, gap),
        ("30", 100_000, n, 0.5, 0.0),
        ("40", 120_000, 40, 0.1, 0.0),
    ):
        for i in range(size):
            female = i < size * women_share
            dept = ["POL", "HHS", "DOT"][i % 3]
            pay = mid * {"POL": 1.05, "HHS": 0.97, "DOT": 1.0}[dept] * np.exp(rng.normal(0, 0.05) - (g if female else 0))
            rows.append({"department": dept, "division": f"{dept} {i % 2}", "gender": "F" if female else "M",
                         "base_salary": round(pay, 2), "grade": grade})  # fmt: skip
    return pd.DataFrame(rows)


@pytest.fixture(scope="module")
def mcg_run(tmp_path_factory: pytest.TempPathFactory) -> tuple[Path, dict[str, object]]:
    base = tmp_path_factory.mktemp("mcg")
    rng = np.random.default_rng(3)
    _year(rng, 0.03).to_csv(base / "salaries_2024.csv", index=False)
    latest = _year(rng, 0.08)
    extra = pd.DataFrame([{"department": "OAG", "division": "x", "gender": "F", "base_salary": "", "grade": "20"},
                          {"department": "OAG", "division": "x", "gender": "M", "base_salary": 90000, "grade": None}])  # fmt: skip
    pd.concat([latest, extra]).to_csv(base / "salaries_2025.csv", index=False)
    out = base / "out"
    return out, mcg.run(download=False, base=base, out=out)


def test_planted_gap_is_flagged_and_recovered(mcg_run) -> None:
    out, summary = mcg_run
    g = pd.read_parquet(out / "mcg_pay_equity_grades.parquet").set_index("grade")
    assert summary["flagged_women_paid_less"] == ["20"] and summary["flags_with_ci_excluding_zero"] == ["20"]
    planted = 100 * (1 - np.exp(-0.08))
    assert g.loc["20", "adjusted_ci_low_pct"] <= planted <= g.loc["20", "adjusted_ci_high_pct"]
    assert g.loc["30", "status"] == "ok" and g.loc["40", "status"] == "suppressed"
    assert g.loc["40", ["adjusted_gap_pct", "n_female", "n_male"]].isna().all()  # group sizes are small cells too


def test_quality_counts_and_trend(mcg_run) -> None:
    _, summary = mcg_run
    q = summary["data_quality"][2025]
    assert q["salary_missing_or_not_positive"] is None and q["no_grade"] is None and q["rows"] is None  # 1, 1 and 2 rows
    assert q["gender_not_f_or_m"] == 0 and q["analysed"] > 0
    trend = summary["pooled_by_year"]
    assert sorted(trend) == [2024, 2025]
    assert trend[2025]["adjusted_gap_pct"] > trend[2024]["adjusted_gap_pct"] > 0
    assert set(summary["sensitivity"]) == {"division_instead_of_department", "excluding_pay_under_half_grade_median"}
    json.dumps(summary, default=str)


def test_schema_contract(tmp_path: Path) -> None:
    pd.DataFrame({"department": ["A"], "gender": ["F"], "base_salary": [1.0], "grade": ["1"]}).to_csv(
        tmp_path / "salaries_2025.csv"
    )
    with pytest.raises(mcg.MCGError, match="division"):
        mcg.load(tmp_path / "salaries_2025.csv")


def test_gap_estimate_drops_people_alone_in_their_department() -> None:
    rng = np.random.default_rng(0)
    g = pd.DataFrame({"female": [1, 0] * 30, "department": ["A"] * 59 + ["SOLO"]})
    g["base_salary"] = np.exp(11 + rng.normal(0, 0.05, 60))
    g["log_pay"] = np.log(g["base_salary"])
    est = gap_estimate(g, mcg.GRADE_CONTROLS, "base_salary")
    assert est["dropped_singletons"] == 1 and est["n_used"] == 59 and est["se_type"] == "HC3"
    assert np.isfinite([est["adjusted_ci_low"], est["adjusted_ci_high"]]).all()
