"""Real-data engagement and intention to leave: the US Federal Employee Viewpoint Survey (FEVS).

Source: the Office of Personnel Management's public release files (https://www.opm.gov/fevs/public-data-file/), one row per
anonymous answer sheet, with the survey weight that makes the answers stand for the whole federal workforce. OPM masks small
groups before release. No row can be linked to a person, to another year or to this project's other sources, and none is tried.

What it adds: engagement measured the official way, checked against the scores OPM published itself, and a model of who is
looking for another job, trained on 2023 answers and tested on 2024 answers. Saying so is not the same as leaving.
"""

from __future__ import annotations

import io
import json
import logging
import re
import zipfile
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd

from pa.config import MIN_CELL, OUTPUTS, RAW
from pa.download import DownloadError, fetch, read_xlsx
from pa.models import holdout
from pa.models.fairness import group_table
from pa.publish import staged
from pa.suppress import is_small

log = logging.getLogger(__name__)

SITE = "https://www.opm.gov"
PAGE = f"{SITE}/fevs/public-data-file/"
FEVS_RAW = RAW / "fevs"
FEVS_OUT = OUTPUTS / "fevs"
ATTRIBUTION = (
    "Source: U.S. Office of Personnel Management, Federal Employee Viewpoint Survey public release data files "
    "(https://www.opm.gov/fevs/public-data-file/); analysed and aggregated by this project."
)
YEARS = (2023, 2024)  # the question numbers below hold for these two; earlier surveys number them differently
ENGAGEMENT = {
    "leaders": ["Q57", "Q58", "Q59", "Q61", "Q62"],
    "supervisors": ["Q48", "Q50", "Q51", "Q52", "Q54"],
    "work_experience": ["Q2", "Q3", "Q4", "Q6", "Q7"],
}
SATISFACTION = ["Q46", "Q70", "Q71", "Q72"]
# published by OPM for the whole government, in whole percent; the run stops if this project's figures differ
OFFICIAL = {2023: {"engagement": 72, "satisfaction": 64}, 2024: {"engagement": 73, "satisfaction": 65}}
MAX_GAP = 1.0  # points: rounding, plus the answers OPM leaves out of the public file

TOPICS = {  # one question each, or the average of a block: what an employer can act on
    "leaders": ENGAGEMENT["leaders"],
    "supervisor": ENGAGEMENT["supervisors"],
    "use_of_talents": ["Q6"],
    "accomplishment": ["Q3"],
    "skill_development": ["Q1"],
    "workload": ["Q5"],
    "pay": ["Q71"],
    "recognition": ["Q69"],
    "involvement": ["Q67"],
    "information": ["Q68"],
}
# Reviewed: opinions given in the same questionnaire as the question about leaving, so a strong link is expected and no later
# information is involved. It also means the model describes who is looking now; it does not forecast.
REVIEWED_GINI_LIMIT = dict.fromkeys(TOPICS, 0.45)
LEAVING = {"A": "staying", "B": "other", "C": "federal_job", "D": "outside_job"}
GROUPS = {
    "tenure": ("DFEDTEN", {"A": "10 years or fewer", "B": "11 to 20 years", "C": "More than 20 years"}),
    "role": ("DSUPER", {"A": "Not a manager", "B": "Manager"}),
    "age": ("DAGEGRP", {"A": "Under 40", "B": "40 or older"}),
    "gender": ("DSEX", {"A": "Male", "B": "Female"}),
    "race": ("DRNO", {"A": "Black", "B": "White", "C": "Asian", "D": "Other groups"}),
}
AUDITED = ["gender", "age", "race"]  # joined after scoring, never given to the model
ITEMS = sorted({q for qs in [*ENGAGEMENT.values(), SATISFACTION, *TOPICS.values()] for q in qs}, key=lambda q: int(q[1:]))
COLUMNS = ["agency", "POSTWT", "DLEAVING", *(c for c, _ in GROUPS.values()), *ITEMS]
NOT_SAID = "Not said"


class FEVSError(RuntimeError):
    """The source could not be read, broke its schema contract, or no longer matches OPM's published scores."""


# -------------------------------------------------------------------- download
def links(page: str) -> dict[int, str]:
    """Survey year -> address of its data file, from OPM's download page."""
    found = re.findall(r'"(/media/[^"]+/(\d{4})_opm_fevs_prdf[^"]*\.zip)"', page, flags=re.IGNORECASE)
    return {int(year): SITE + path for path, year in found}


def _agency_names(book: Path) -> dict[str, str]:
    """The codebook's sheet of agency codes: the one with four or more two-letter codes and a CODE column."""
    with zipfile.ZipFile(book) as z:
        sheets = re.findall(r'<sheet [^>]*name="([^"]+)"', z.read("xl/workbook.xml").decode("utf-8"))
    for name in sheets:
        table = read_xlsx(book, name.replace("&amp;", "&"))
        table.columns = [str(c).strip().upper() for c in table.columns]
        if {"CODE", "NAME"} <= set(table.columns) and table["CODE"].dropna().str.len().median() == 2:
            t = table.dropna(subset=["CODE", "NAME"])
            return {k.strip(): v.strip() for k, v in zip(t["CODE"], t["NAME"], strict=True)}
    raise FEVSError(f"{book.name}: no sheet of agency codes")


def unpack(archive: Path, year: int, base: Path) -> None:
    """Keep the wanted columns of a survey year, and the agency names, from OPM's archive."""
    with zipfile.ZipFile(archive) as z:
        data = [n for n in z.namelist() if n.lower().endswith(".csv")]
        books = [n for n in z.namelist() if "codebook" in n.lower() and n.lower().endswith(".xlsx")]
        if len(data) != 1 or len(books) != 1:
            raise FEVSError(f"{archive.name}: expected one data file and one codebook, found {data + books}")
        with z.open(data[0]) as f:
            head = pd.read_csv(io.BytesIO(f.readline())).columns
        missing = [c for c in COLUMNS if c not in head]
        if missing:
            raise FEVSError(f"{archive.name}: missing columns {missing}")
        with z.open(data[0]) as f:
            df = pd.read_csv(f, usecols=COLUMNS, dtype=str)
        book = base / f"codebook_{year}.xlsx"
        book.write_bytes(z.read(books[0]))
    (base / f"agencies_{year}.json").write_text(json.dumps(_agency_names(book), indent=2))
    book.unlink()
    df.to_parquet(base / f"answers_{year}.parquet", index=False)
    log.info("FEVS %s: %s answer sheets", year, len(df))


def download(base: Path = FEVS_RAW) -> None:
    base.mkdir(parents=True, exist_ok=True)
    wanted = [y for y in YEARS if not (base / f"answers_{y}.parquet").exists()]
    if not wanted:
        return
    try:
        found = links(fetch(PAGE, base / "page.html").read_text(encoding="utf-8", errors="replace"))
        for year in wanted:
            if year not in found:
                raise FEVSError(f"no {year} data file on {PAGE}")
            archive = fetch(found[year], base / f"{year}.zip")
            unpack(archive, year, base)
            archive.unlink()
    except DownloadError as exc:
        raise FEVSError(str(exc)) from exc


# -------------------------------------------------------------------- measures
def clean(raw: pd.DataFrame) -> pd.DataFrame:
    """Answers as 1 to 5 ('do not know' and blanks as missing), the weight, and plain group names."""
    out = pd.DataFrame({q: pd.to_numeric(raw[q], errors="coerce") for q in ITEMS})
    if not out.stack().between(1, 5).all():
        raise FEVSError("an answer lies outside 1 to 5")
    out["agency"] = raw["agency"]
    out["weight"] = pd.to_numeric(raw["POSTWT"], errors="coerce")
    if out[["agency", "weight"]].isna().any(axis=None) or (out["weight"] <= 0).any():
        raise FEVSError("an answer sheet has no agency or no survey weight")
    unknown = set(raw["DLEAVING"].dropna()) - set(LEAVING)
    if unknown:
        raise FEVSError(f"unknown answers about leaving: {sorted(unknown)}")
    out["leaving"] = raw["DLEAVING"].map(LEAVING)
    for name, (column, labels) in GROUPS.items():
        out[name] = raw[column].map(labels).fillna(NOT_SAID)
    return out


def positive(df: pd.DataFrame, items: list[str]) -> pd.Series:
    """Weighted percent of answers that are 4 or 5, per question, among those who answered it."""
    w = df["weight"].to_numpy()[:, None]
    a = df[items].to_numpy(dtype=float)
    given = ~np.isnan(a)
    return pd.Series(100 * ((a >= 4) * w).sum(axis=0) / (given * w).sum(axis=0), index=items)


def scores(df: pd.DataFrame) -> dict[str, float]:
    """OPM's indices: the average percent positive of a block, and engagement as the average of its three blocks."""
    blocks = {name: float(positive(df, items).mean()) for name, items in ENGAGEMENT.items()}
    return {
        "engagement": float(np.mean(list(blocks.values()))),
        **blocks,
        "satisfaction": float(positive(df, SATISFACTION).mean()),
    }


def leaving_shares(df: pd.DataFrame) -> dict[str, float]:
    """Weighted percent of each answer to 'are you considering leaving within the next year', among those who answered."""
    d = df[df["leaving"].notna()]
    total = d["weight"].sum()
    return {k: float(100 * d.loc[d["leaving"] == k, "weight"].sum() / total) for k in LEAVING.values()}


def _row(df: pd.DataFrame) -> dict[str, float]:
    said = leaving_shares(df)
    return {
        "answers": len(df),
        **{k: round(v, 1) for k, v in scores(df).items()},
        **{k: round(v, 1) for k, v in said.items()},
        "another_job": round(said["federal_job"] + said["outside_job"], 1),
    }


def check(found: dict[int, dict[str, float]]) -> dict[str, Any]:
    """This project's whole-government scores next to OPM's own. The run stops if they differ by more than rounding."""
    out = {}
    for year, official in OFFICIAL.items():
        for name, value in official.items():
            gap = found[year][name] - value
            out[f"{name}_{year}"] = {"opm": value, "this_project": round(found[year][name], 1)}
            if abs(gap) > MAX_GAP:
                raise FEVSError(f"{name} {year}: {found[year][name]:.1f}% against OPM's {value}%; nothing published")
    return out


def agencies(years: dict[int, pd.DataFrame], names: dict[str, str]) -> pd.DataFrame:
    """One row per agency in the latest survey, with the change in engagement where it was in the one before."""
    before, now = (years[y] for y in YEARS)
    earlier = {str(a): scores(g)["engagement"] for a, g in before.groupby("agency") if len(g) >= MIN_CELL}
    rows = []
    for code, g in now.groupby("agency"):
        if len(g) >= MIN_CELL:
            row = {"agency": names.get(str(code), str(code)).removeprefix("United States "), **_row(g)}
            few = is_small(int(g["leaving"].isin(["federal_job", "outside_job"]).sum()))
            row = {k: v for k, v in row.items() if k not in LEAVING.values()} | ({"another_job": None} if few else {})
            row["engagement_change"] = round(scores(g)["engagement"] - earlier[str(code)], 1) if str(code) in earlier else None
            rows.append(row)
    return pd.DataFrame(rows).sort_values("answers", ascending=False).reset_index(drop=True)


def segments(df: pd.DataFrame) -> pd.DataFrame:
    rows = [
        {"dimension": dim, "group": str(g), **_row(d)}
        for dim in GROUPS
        for g, d in df.groupby(dim)
        if g != NOT_SAID and len(d) >= MIN_CELL
    ]
    return pd.DataFrame(rows)


def drivers(df: pd.DataFrame) -> pd.DataFrame:
    """Percent looking for another job among people who judge a topic well (average 4 or more) and badly (2 or less)."""
    d = df[df["leaving"].notna()]
    job = d["leaving"].isin(["federal_job", "outside_job"])
    rows = []
    for topic, items in TOPICS.items():
        score = d[items].mean(axis=1)
        row: dict[str, Any] = {"topic": topic}
        for name, mask in (("good", score >= 4), ("bad", score <= 2)):
            row[f"{name}_answers"] = int(mask.sum())
            row[f"looking_if_{name}"] = round(float(100 * d.loc[mask & job, "weight"].sum() / d.loc[mask, "weight"].sum()), 1)
        row["difference"] = round(row["looking_if_bad"] - row["looking_if_good"], 1)
        rows.append(row)
    return pd.DataFrame(rows).sort_values("difference", ascending=False).reset_index(drop=True)


# -------------------------------------------------------------------- model
def features(df: pd.DataFrame) -> pd.DataFrame:
    """The ten topics on a 1 to 5 scale, time in government, role and agency. People who skipped the question are left out."""
    d = df[df["leaving"].notna()]
    x = pd.DataFrame({topic: d[items].mean(axis=1) for topic, items in TOPICS.items()})
    for c in ("tenure", "role", "agency"):
        x[c] = d[c].astype("category")
    x["label"] = d["leaving"].isin(["federal_job", "outside_job"]).astype(int)
    return x


def model(years: dict[int, pd.DataFrame], seed: int = 42) -> tuple[dict[str, Any], pd.DataFrame]:
    """Who is looking for another job: learned from one survey, tested on the next."""
    train, test = (features(years[y]) for y in YEARS)
    test["agency"] = test["agency"].astype(str).where(test["agency"].isin(train["agency"].cat.categories))
    both = pd.CategoricalDtype(sorted(set(train["agency"].astype(str))))
    train["agency"], test["agency"] = train["agency"].astype(both), test["agency"].astype(both)
    held_out = np.random.default_rng(seed).random(len(train)) < 0.2
    result, p = holdout.evaluate(
        train[~held_out],
        train[held_out],
        test,
        list(TOPICS),
        ["tenure", "role", "agency"],
        simple=["tenure"],
        reviewed=REVIEWED_GINI_LIMIT,
        seed=seed,
    )
    scored = years[YEARS[1]].loc[test.index, AUDITED].assign(label=test["label"], p=p)
    fair = pd.concat([group_table(scored[scored[g] != NOT_SAID], g) for g in AUDITED], ignore_index=True)
    return {"trained_on": YEARS[0], "tested_on": YEARS[1], **result}, fair.round(4)


def run(download_first: bool = True, base: Path = FEVS_RAW, out: Path = FEVS_OUT) -> dict[str, Any]:
    if download_first:
        download(base)
    if not all((base / f"answers_{y}.parquet").exists() for y in YEARS):
        raise FEVSError("no cached survey files; run without --skip-download first")
    years = {y: clean(pd.read_parquet(base / f"answers_{y}.parquet")) for y in YEARS}
    names = json.loads((base / f"agencies_{YEARS[1]}.json").read_text())
    overall = {y: _row(d) for y, d in years.items()}
    reconciled = check({y: scores(d) for y, d in years.items()})
    latest = years[YEARS[1]]
    result, fair = model(years)
    summary: dict[str, Any] = {
        "source": ATTRIBUTION,
        "latest_year": YEARS[1],
        "label": "considering leaving within a year for another job, inside or outside the federal government",
        "overall": {str(y): r for y, r in overall.items()},
        "against_opm": reconciled,
        "no_answer_about_leaving_pct": round(100 * float(latest["leaving"].isna().mean()), 1),
        "model": result,
    }
    with staged(out) as (new,):
        agencies(years, names).to_parquet(new / "fevs_agencies.parquet", index=False)
        segments(latest).to_parquet(new / "fevs_segments.parquet", index=False)
        drivers(latest).to_parquet(new / "fevs_drivers.parquet", index=False)
        fair.to_parquet(new / "fevs_fairness.parquet", index=False)
        (new / "fevs_summary.json").write_text(json.dumps(summary, indent=2))
    return summary
