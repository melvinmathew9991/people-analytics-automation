"""OPM real-data track, tested offline on small files shaped like OPM's FWD record-level parquet."""

from __future__ import annotations

import json
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from pa.opm import analyse, source

MONTHS = pd.period_range("2021-10", periods=43, freq="M")
COMMON = {
    "occupational_category": "PROFESSIONAL",
    "occupational_series_code": "0110",
    "age_bracket": "30-34",
    "supervisory_status": "ALL OTHER POSITIONS",
}


def _employment(month: pd.Period, big: int, small: int) -> pd.DataFrame:
    rows = [{"department": "DEPT A", "length_of_service_years": "0.5" if i % 4 == 0 else "6.2"} for i in range(big)]
    rows += [{"department": "DEPT B", "length_of_service_years": "12.0"} for _ in range(small)]
    df = pd.DataFrame(rows).assign(**COMMON, count="1", snapshot_yyyymm=month.strftime("%Y%m"))
    return df


def _separations(quits: int, retirements: int, drp: bool) -> pd.DataFrame:
    codes = ["SC"] * quits + ["SD"] * retirements + ["SA"]  # one transfer out, excluded from separation rate
    df = pd.DataFrame({"separation_category_code": codes, "department": "DEPT A", "length_of_service_years": "0.5"})
    df = df.assign(**COMMON, count="1")
    df.loc[0, "occupational_category"] = "NO DATA REPORTED"  # as OPM reports most separations since mid-2024
    if drp:
        df["drp_indicator"] = ["Y"] + ["N"] * (len(df) - 1)
    return df


def _accessions(hires: int) -> pd.DataFrame:
    df = pd.DataFrame({"accession_category_code": ["AC"] * hires, "department": "DEPT A", "length_of_service_years": "0.0"})
    return df.assign(**COMMON, count="1")


def _write_month(base: Path, month: pd.Period, frames: dict[str, pd.DataFrame]) -> None:
    raw, agg = base / "files", base / "agg"
    raw.mkdir(parents=True, exist_ok=True)
    agg.mkdir(parents=True, exist_ok=True)
    for dataset, df in frames.items():
        ref = source.FileRef(dataset, month.year, month.month, 1)
        path = raw / f"{ref.stem}.parquet"
        df.to_parquet(path, index=False)
        source.aggregate(path, ref, agg)


@pytest.fixture(scope="module")
def opm_run(tmp_path_factory: pytest.TempPathFactory) -> tuple[Path, dict[str, object]]:
    base = tmp_path_factory.mktemp("opm")
    for i, m in enumerate(MONTHS):
        big = 200 + i  # grows by one a month: 4 hires; 1 quit, 1 retirement, 1 transfer out
        _write_month(
            base,
            m,
            {
                "employment": _employment(m, big, small=5),
                "accessions": _accessions(4),
                "separations": _separations(1, 1, drp=i >= 30),  # DRP flag only exists in later files
            },
        )
    out = base / "out"
    summary = analyse.run("2021-10", None, download=False, base=base, db=base / "opm.duckdb", out=out)
    return out, summary


def test_kpis_match_hand_computation(opm_run) -> None:
    out, summary = opm_run
    k = pd.read_parquet(out / "opm_kpis.parquet")
    last = k[(k["month"] == k["month"].max()) & (k["unit"] == "DEPT A")].set_index("kpi")["value"]
    avg_hc = np.mean([200 + i for i in range(31, 43)])
    # the federal total is 247 and DEPT B has 5 people: showing DEPT A's 242 would give that away
    federal = k[(k["month"] == k["month"].max()) & (k["unit"] == "All")].set_index("kpi")["value"]
    assert federal["headcount"] == 247 and federal["net_change_12m"] == 12
    assert np.isnan(last["headcount"]) and np.isnan(last["net_change_12m"])
    assert last["quit_rate_12m"] == pytest.approx(12 / avg_hc)
    assert last["separation_rate_12m"] == pytest.approx(24 / avg_hc)  # quits + retirements, transfer excluded
    assert last["new_hires_12m"] == 48
    assert last["drp_separations_12m"] == 12
    assert summary["data_quality_passed"] is True


def test_small_departments_are_suppressed(opm_run) -> None:
    out, _ = opm_run
    k = pd.read_parquet(out / "opm_kpis.parquet")
    small = k[k["unit"] == "DEPT B"]
    assert small["suppressed"].all() and small["value"].isna().all()
    assert small["base"].isna().all()  # the headcount itself is a small count too
    assert not (out / "opm_dept_month.parquet").exists()


def test_segments_and_forecast(opm_run) -> None:
    out, _ = opm_run
    seg = pd.read_parquet(out / "opm_segments.parquet")
    los = seg[(seg["dimension"] == "length_of_service") & (seg["period"] == "latest_12m")].set_index("segment")
    assert los.loc["<1", "quit_rate"] > 0 and los.loc["5-9", "quits"] == 0
    shown = los.dropna(subset=["quit_rate"])
    assert (shown["quit_rate_ci_low"] <= shown["quit_rate"] + 1e-12).all() and los.loc["10-19", "suppressed"]
    fc = json.loads((out / "opm_forecast.json").read_text())
    assert fc["series"] == ["All"] and fc["origins"] == 43 - 36 - 6 + 1


def test_reconciliation_and_quality_report(opm_run) -> None:
    out, _ = opm_run
    dq = json.loads((out / "opm_dq_report.json").read_text())
    rec = next(c for c in dq["checks"] if c["check"] == "stock_flow_reconciliation")
    assert rec["passed"] and rec["median_gap_pct"] == pytest.approx(0.0, abs=1e-9)
    cat = next(c for c in dq["checks"] if c["check"] == "separation_category_known")
    assert (
        cat["passed"] and cat["share_still_unknown"] == 0 and cat["share_imputed"] == pytest.approx(1 / 3, abs=1e-4)
    )  # rounded in the report


def test_unknown_segments_left_out(opm_run) -> None:
    out, _ = opm_run
    seg = pd.read_parquet(out / "opm_segments.parquet")
    assert not seg["segment"].isin(analyse.NOT_A_SEGMENT).any()
    occ = seg[(seg["dimension"] == "occupational_category") & (seg["period"] == "latest_12m")].set_index("segment")
    assert occ.loc["PROFESSIONAL", "separations"] == 24  # the 'NO DATA REPORTED' quit is filled in from its series


def test_missing_month_stops_publication(tmp_path: Path) -> None:
    for m in (MONTHS[0], MONTHS[2]):  # month 2 missing
        _write_month(
            tmp_path,
            m,
            {"employment": _employment(m, 50, 0), "accessions": _accessions(1), "separations": _separations(1, 0, False)},
        )
    with pytest.raises(analyse.OPMQualityError, match="every_month_present"):
        analyse.run("2021-10", "2021-12", download=False, base=tmp_path, db=tmp_path / "x.duckdb", out=tmp_path / "out")
    assert not (tmp_path / "out").exists() and (tmp_path / "opm_dq_failed.json").exists()


def test_schema_contract(tmp_path: Path) -> None:
    df = _separations(1, 0, False).drop(columns=["separation_category_code"])
    df.to_parquet(tmp_path / "s.parquet", index=False)
    with pytest.raises(source.SourceError, match="separation_category_code"):
        source.aggregate(tmp_path / "s.parquet", source.FileRef("separations", 2021, 10, 1), tmp_path)


def test_window_and_versions(tmp_path: Path) -> None:
    refs = [source.FileRef("separations", y, m, 1) for y, m in [(2021, 9), (2021, 10), (2026, 10)]]
    assert [r.month for r in source.in_window(refs, "2021-10", "2026-09")] == [10]
    for v in (1, 2):
        (tmp_path / f"meta_separations_202110_v{v}.json").write_text("{}")
    source.drop_old_versions(source.FileRef("separations", 2021, 10, 2), tmp_path)
    assert [p.name for p in tmp_path.iterdir()] == ["meta_separations_202110_v2.json"]
