"""Every KPI recalculated from the raw exports with pandas: no warehouse, no SQL, no code shared with the pipeline."""

from __future__ import annotations

import numpy as np
import pandas as pd
import pytest

from pa.kpis import catalogue

HIRING = {"internal_fill_rate_12m", "time_to_fill_days", "cost_per_hire_eur_12m", "offer_acceptance_12m"}


def _month(dates: pd.Series) -> pd.Series:
    return pd.to_datetime(dates).dt.to_period("M")


def _by_unit(d: pd.DataFrame, value: str, how: str, months: pd.PeriodIndex) -> pd.DataFrame:
    """Month by unit table of ``how`` over ``value``, with an 'All' column over every row."""
    t = d.pivot_table(index="month", columns="unit", values=value, aggfunc=how)
    t["All"] = d.groupby("month")[value].agg(how)
    return t.reindex(months)


def _people(raw, months: pd.PeriodIndex) -> pd.DataFrame:
    """One row per worker and month employed, with the unit, job and scores known at the month end."""
    read = lambda name: pd.read_csv(raw / name)  # noqa: E731
    w = read("hris_workers.csv")[
        ["Worker_ID", "Hire_Date", "Termination_Date", "Termination_Type", "Regretted", "Location_Country"]
    ]
    jobs = read("hris_job_history.csv").sort_values(["Effective_Date", "Event_ID"])
    surveys = read("survey_responses.csv").sort_values("Survey_Date")
    ranges = read("hris_pay_ranges.csv").rename(columns={"Country": "Location_Country"})
    rows = []
    for m in months:
        first, last = str(m.start_time.date()), str(m.end_time.date())  # ISO dates compare correctly as text
        here = w[(w["Hire_Date"] <= last) & (w["Termination_Date"].isna() | (w["Termination_Date"] >= first))]
        job = jobs[jobs["Effective_Date"] <= last].drop_duplicates("Worker_ID", keep="last")
        score = surveys[surveys["Survey_Date"] <= last].drop_duplicates("Worker_ID", keep="last")
        d = here.merge(job, on="Worker_ID").merge(score[["Worker_ID", "Engagement_Score"]], on="Worker_ID", how="left")
        assert len(d) == len(here)
        left = d["Termination_Date"].notna() & (d["Termination_Date"] <= last)
        rows.append(d.assign(month=m, left=left, joined=d["Hire_Date"] >= first))
    d = pd.concat(rows).merge(ranges[["Job_Family", "Job_Level", "Location_Country", "Range_Mid"]], how="left")
    return d.assign(
        unit=d["Business_Unit"],
        active=(~d["left"]).astype(int),
        hires=d["joined"].astype(int),
        voluntary=(d["left"] & (d["Termination_Type"] == "Voluntary")).astype(int),
        regretted=(d["left"] & (d["Regretted"] == "Y")).astype(int),
        compa=d["Base_Pay_Annual"] / d["Range_Mid"],
    )


@pytest.fixture(scope="module")
def expected(pipeline) -> dict[str, pd.DataFrame]:
    paths, _ = pipeline
    raw = paths.raw
    months = pd.period_range("2021-10", "2026-09", freq="M")
    p = _people(raw, months)
    staff = p[p["active"] == 1]
    total = lambda d, col: _by_unit(d, col, "sum", months).fillna(0)  # noqa: E731
    year = lambda t: t.rolling(12).sum()  # noqa: E731
    headcount = total(p, "active")
    average = headcount.rolling(12).mean()

    history = pd.read_csv(raw / "hris_job_history.csv")
    unit_of = history.drop_duplicates("Org_Unit").set_index("Org_Unit")["Business_Unit"]
    r = pd.read_csv(raw / "ats_requisitions.csv")
    r["unit"] = r["Org_Unit"].map(unit_of)
    a = pd.read_csv(raw / "ats_applications.csv").merge(r[["Req_ID", "unit"]], on="Req_ID")
    filled = r[r["Status"] == "Filled"].assign(month=lambda d: _month(d["Filled_Date"]), n=1)
    filled["days"] = (pd.to_datetime(filled["Filled_Date"]) - pd.to_datetime(filled["Opened_Date"])).dt.days
    filled["internal"] = filled["Internal_Fill"].astype(int)
    outside = filled[~filled["Internal_Fill"]]
    offers = a[a["Final_Stage"].isin(["Hired", "Offer Declined"])].assign(month=lambda d: _month(d["Applied_Date"]), n=1)
    offers["accepted"] = (offers["Final_Stage"] == "Hired").astype(int)
    return {
        "headcount": headcount,
        "hires": total(p, "hires"),
        "voluntary_attrition_12m": year(total(p, "voluntary")) / average,
        "regretted_attrition_12m": year(total(p, "regretted")) / average,
        "engagement": _by_unit(staff, "Engagement_Score", "mean", months),
        "compa_ratio": _by_unit(staff, "compa", "mean", months),
        "internal_fill_rate_12m": year(total(filled, "internal")) / year(total(filled, "n")),
        "time_to_fill_days": _by_unit(filled, "days", "median", months),
        "cost_per_hire_eur_12m": year(total(outside, "Hiring_Cost_EUR")) / year(total(outside, "n")),
        "offer_acceptance_12m": year(total(offers, "accepted")) / year(total(offers, "n")),
    }


# published to the nearest 100 EUR; compa-ratios are rounded to 4 decimals per person before averaging
TOLERANCE = {"cost_per_hire_eur_12m": 50.001, "compa_ratio": 5.1e-5}


@pytest.mark.parametrize("kpi", list(catalogue()))
def test_kpi_matches_the_raw_exports(pipeline, expected, kpi) -> None:
    paths, _ = pipeline
    k = pd.read_parquet(paths.outputs / "kpi_unit_month.parquet")
    k = k[k["kpi"] == kpi].assign(month=lambda d: d["month"].dt.to_period("M"))
    want = expected[kpi].rename_axis(index="month", columns="business_unit").stack().rename("want").reset_index()
    both = k.merge(want, on=["month", "business_unit"], how="left")
    shown = both[both["value"].notna()]
    assert shown["want"].notna().all()
    off = shown[~np.isclose(shown["value"], shown["want"], rtol=0, atol=TOLERANCE.get(kpi, 1e-9))]
    assert off.empty, off.head().to_string()
    if kpi == "cost_per_hire_eur_12m":
        assert (shown["value"] % 100 == 0).all()
    # enough cells to mean something: the company row for every full window, and at least three units
    company = shown[shown["business_unit"] == "All"]
    assert len(company) >= (49 if kpi.endswith("_12m") else 50), len(company)
    assert shown.loc[shown["business_unit"] != "All", "business_unit"].nunique() >= 3 or kpi == "time_to_fill_days"


def test_a_blank_kpi_is_always_a_hidden_or_unfinished_one(pipeline, expected) -> None:
    """A blank must come from the suppression rule or from a window with under 12 months, never from a lost row."""
    paths, _ = pipeline
    k = pd.read_parquet(paths.outputs / "kpi_unit_month.parquet")
    assert len(k) == len(catalogue()) * 60 * 7 and not k.duplicated(["kpi", "month", "business_unit"]).any()
    blank = k[k["value"].isna() & ~k["suppressed"]]
    assert (blank["month"] < "2022-09-01").all() and blank["kpi"].str.endswith("_12m").all()
