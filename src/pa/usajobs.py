"""Real-data hiring: US federal job announcements and whether they led to a selection.

Source: "Federal Hiring Assessments and Selection Outcome Dataset", General Services Administration, on data.gov. One row
per job announcement of the 24 largest agencies, opened October 2019 to December 2023, with its number of applications.
There is nothing about applicants. A selection means the hiring manager picked someone from the list of candidates: it is
not an offer or a start date, and interviews and offers are not in the data.

What it adds: how many people apply, how often an announcement ends with nobody selected, and a model of that outcome from
what is known on the closing date, trained on earlier announcements and tested on later ones.
"""

from __future__ import annotations

import json
import logging
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd

from pa.config import OUTPUTS, RAW
from pa.download import DownloadError, fetch, read_xlsx
from pa.models import holdout
from pa.publish import staged

log = logging.getLogger(__name__)

DATASET = "https://catalog.data.gov/dataset/federal-hiring-assessments-and-selection-outcome-dataset"
_FILES = "https://inventory.data.gov/dataset/4189591b-d78e-4ad3-9d75-582175ad0b3f/resource"
_NAME = "download/hiring_selections_and_outcomes_public_data_set_as_of_dec_31_2023"
FILES = {
    "fy2020_fy2021": f"{_FILES}/ef9d8bb1-2b4f-4618-98d1-bf96deaa6503/{_NAME}_fy2020_fy2021.xlsx",
    "fy2022_fy2023": f"{_FILES}/dc0a8624-0f45-4d39-97d7-2a6694810d19/{_NAME}_fy2022_fy2023.xlsx",
    "fy2024": f"{_FILES}/6de5e82a-3e16-491c-baf9-204c3b2f4767/{_NAME}_fy2024.xlsx",
}
USAJOBS_RAW = RAW / "usajobs"
USAJOBS_OUT = OUTPUTS / "usajobs"
ATTRIBUTION = (
    f"Source: U.S. General Services Administration, Federal Hiring Assessments and Selection Outcome Dataset ({DATASET}), "
    "announcements as of 31 December 2023; analysed and aggregated by this project."
)
COLUMNS = {
    "USAJOBS_Control_Number": "id",
    "Agency": "agency",
    "Bureau": "bureau",
    "Job_Series_Number": "series",
    "Job_Series_Title": "occupation",
    "Grade": "grade",
    "Vacancy_Announcement_Types": "open_to",
    "Appointment_Type": "appointment",
    "Announcement_Open_Date": "opened",
    "Announcement_Close_Date": "closed",
    "Application_Limit_Set?": "limited",
    "Assessment_Groupings": "assessment",
    "Total_Applications": "applications",
    "Selection_Made_off_this_Job_Announcement": "selected",
}
AS_OF = pd.Timestamp("2023-12-31")
SETTLE_DAYS = 180  # a selection can take months, so later announcements would look unsuccessful only because they are recent
TEST_DAYS = 365
VALIDATION_DAYS = 180
MIN_ADS = 100  # an agency, occupation or band with fewer announcements is not listed
APPLICATION_BANDS = [-1, 0, 4, 9, 24, 49, 99, 249, np.inf]
APPLICATION_LABELS = ["None", "1 to 4", "5 to 9", "10 to 24", "25 to 49", "50 to 99", "100 to 249", "250 or more"]
OPEN_TO = {"DE": "public", "ST": "status", "IMP": "agency", "MP": "status"}
NUMERIC = ["grade_low", "days_open", "limited", "log_applications", "month_closed"]
CATEGORICAL = ["agency", "family", "open_to", "appointment", "assessment"]


class USAJobsError(RuntimeError):
    """The source could not be read or broke its schema contract."""


# -------------------------------------------------------------------- download
def download(base: Path = USAJOBS_RAW) -> None:
    """Fetch each spreadsheet once and keep the wanted columns. The files are large, so they are deleted after reading."""
    base.mkdir(parents=True, exist_ok=True)
    for name, url in FILES.items():
        dest = base / f"{name}.parquet"
        if dest.exists():
            continue
        try:
            book = fetch(url, base / f"{name}.xlsx")
            convert(book, dest)
        except DownloadError as exc:
            raise USAJobsError(str(exc)) from exc
        book.unlink()


def convert(book: Path, dest: Path) -> None:
    raw = read_xlsx(book)
    missing = [c for c in COLUMNS if c not in raw.columns]
    if missing:
        raise USAJobsError(f"{book.name}: missing columns {missing}")
    raw[list(COLUMNS)].to_parquet(dest, index=False)
    log.info("%s: %s announcements", book.stem, len(raw))


# -------------------------------------------------------------------- cleaning
def _date(values: pd.Series) -> pd.Series:
    """Spreadsheet day numbers, or dates written out."""
    days = pd.to_numeric(values, errors="coerce")
    written = pd.to_datetime(values.where(days.isna()), errors="coerce", format="mixed")
    return (pd.Timestamp("1899-12-30") + pd.to_timedelta(days, unit="D")).fillna(written).dt.normalize()


def audience(types: pd.Series) -> pd.Series:
    """Who may apply: anyone, federal employees and others with status, or only the agency's own staff."""

    def one(value: str | None) -> str:
        kinds = {OPEN_TO.get(t.strip(), "") for t in (value or "").split(",")}
        names = {"public": "The public", "status": "Federal employees", "agency": "The agency's own staff"}
        return next((names[k] for k in ("public", "status", "agency") if k in kinds), "Not said")

    return types.map(one, na_action=None)


def clean(raw: pd.DataFrame) -> tuple[pd.DataFrame, dict[str, int]]:
    """One row per announcement with usable dates and applications, and how many rows were left out for what reason."""
    df = raw.rename(columns=COLUMNS).replace({"NULL": None, "": None, "N/A": None})
    lost = {"rows": len(df)}

    def keep(mask: pd.Series, why: str) -> None:
        nonlocal df
        lost[why] = int((~mask).sum())
        df = df[mask]

    keep(~df.duplicated("id", keep="last"), "same_announcement_again")
    df = df.assign(opened=_date(df["opened"]), closed=_date(df["closed"]))
    days = (df["closed"] - df["opened"]).dt.days
    keep(days.between(0, 366), "no_or_impossible_dates")
    keep(df["closed"] <= AS_OF, "still_open")
    df = df.assign(applications=pd.to_numeric(df["applications"], errors="coerce"))
    keep(df["applications"].notna(), "applications_not_given")
    keep(df["selected"].isin(["Yes", "No"]), "outcome_not_given")
    out = df.assign(
        selected=(df["selected"] == "Yes").astype(int),
        days_open=(df["closed"] - df["opened"]).dt.days + 1,
        open_to=audience(df["open_to"]),
        limited=(df["limited"] == "Yes").astype(int),
        family=df["series"].str.extract(r"(\d{3,4})", expand=False).str.zfill(4).str[:2] + "00",
        grade_low=pd.to_numeric(df["grade"].str.extract(r"(\d+)", expand=False), errors="coerce"),
        log_applications=np.log1p(df["applications"]),
        month_closed=df["closed"].dt.month,
    )
    lost["used"] = len(out)
    return out.sort_values(["closed", "id"]).reset_index(drop=True), lost


def settled(df: pd.DataFrame) -> pd.DataFrame:
    """Announcements that closed long enough ago for a selection to have been recorded."""
    return df[df["closed"] <= AS_OF - pd.Timedelta(days=SETTLE_DAYS)]


# -------------------------------------------------------------------- tables
def summarise(df: pd.DataFrame, by: str) -> pd.DataFrame:
    t = df.groupby(by, observed=True).agg(
        announcements=("id", "size"),
        median_applications=("applications", "median"),
        median_days_open=("days_open", "median"),
        selection_rate=("selected", "mean"),
    )
    return t[t["announcements"] >= MIN_ADS].round({"selection_rate": 4}).reset_index()


def quarters(df: pd.DataFrame) -> pd.DataFrame:
    """Per closing quarter; the outcome is left blank until it has had time to settle."""
    q = summarise(df.assign(quarter=df["closed"].dt.to_period("Q").dt.to_timestamp()), "quarter")
    done = q["quarter"] + pd.offsets.QuarterEnd(0) <= AS_OF - pd.Timedelta(days=SETTLE_DAYS)
    q["selection_rate"] = q["selection_rate"].where(done)
    return q


def model(df: pd.DataFrame, seed: int = 42) -> dict[str, Any]:
    """Will an announcement end in a selection? Learned from earlier closing dates, tested on the last settled year.

    Announcements nobody applied to are left out: nobody can be selected, and counting them would flatter the model.
    """
    last = df["closed"].max()
    df = df[df["applications"] > 0]
    test_from = last - pd.Timedelta(days=TEST_DAYS - 1)
    x = df[[*NUMERIC, *CATEGORICAL, "closed", "bureau"]].assign(label=df["selected"], bureau=df["bureau"].fillna("Not said"))
    train, test = x[x["closed"] < test_from], x[x["closed"] >= test_from].copy()
    if train["label"].nunique() < 2 or test["label"].nunique() < 2:
        raise USAJobsError("no announcements with both outcomes on each side of the time split")
    train = train.copy()
    for c in CATEGORICAL:
        known = pd.CategoricalDtype(sorted(train[c].dropna().unique()))  # a value first seen later counts as missing
        train[c], test[c] = train[c].astype(known), test[c].astype(known)
    recent = train["closed"] > train["closed"].max() - pd.Timedelta(days=VALIDATION_DAYS)
    result, _ = holdout.evaluate(
        train[~recent], train[recent], test, NUMERIC, CATEGORICAL, simple=["log_applications"], group="bureau", seed=seed
    )
    period = {
        "train_closed": [str(train["closed"].min().date()), str(train["closed"].max().date())],
        "test_closed": [str(test_from.date()), str(last.date())],
    }
    return {"label": "at least one selection recorded, among announcements with at least one application", **period, **result}


def run(download_first: bool = True, base: Path = USAJOBS_RAW, out: Path = USAJOBS_OUT) -> dict[str, Any]:
    if download_first:
        download(base)
    paths = [base / f"{name}.parquet" for name in FILES]
    if not all(p.exists() for p in paths):
        raise USAJobsError("no cached hiring files; run without --skip-download first")
    df, lost = clean(pd.concat([pd.read_parquet(p) for p in paths], ignore_index=True))
    done = settled(df)
    year = done[done["closed"] > done["closed"].max() - pd.Timedelta(days=TEST_DAYS)]
    bands = year.assign(band=pd.cut(year["applications"], APPLICATION_BANDS, labels=APPLICATION_LABELS).astype(str))
    summary: dict[str, Any] = {
        "source": ATTRIBUTION,
        "as_of": str(AS_OF.date()),
        "settle_days": SETTLE_DAYS,
        "rows": lost,
        "last_settled_year": {
            "from": str(year["closed"].min().date()),
            "to": str(year["closed"].max().date()),
            "announcements": int(len(year)),
            "applications": int(year["applications"].sum()),
            "median_applications": float(year["applications"].median()),
            "median_days_open": float(year["days_open"].median()),
            "selection_rate": round(float(year["selected"].mean()), 4),
        },
        "model": model(done),
    }
    groups = pd.concat(
        [
            summarise(frame, by).rename(columns={by: "group"}).assign(dimension=by)
            for frame, by in ((year, "agency"), (year, "occupation"), (year, "open_to"), (year, "assessment"), (bands, "band"))
        ],
        ignore_index=True,
    )
    with staged(out) as (new,):
        quarters(df).to_parquet(new / "usajobs_quarters.parquet", index=False)
        groups.to_parquet(new / "usajobs_groups.parquet", index=False)
        (new / "usajobs_summary.json").write_text(json.dumps(summary, indent=2))
    return summary
