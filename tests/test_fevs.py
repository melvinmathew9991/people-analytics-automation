"""Federal employee survey track: every measure against hand-worked examples, the source checks and a small run. Offline."""

from __future__ import annotations

import json
import zipfile

import numpy as np
import pandas as pd
import pytest

from pa import fevs
from pa.config import OUTPUTS
from pa.download import DownloadError


def sheets(n: int, seed: int = 0, agencies: tuple[str, ...] = ("AA", "BB")) -> pd.DataFrame:
    """Made-up answer sheets as OPM writes them. People who answer low are more often looking for another job."""
    rng = np.random.default_rng(seed)
    mood = rng.normal(0, 1, n)
    raw = pd.DataFrame(
        {q: np.clip(np.round(3.6 + 0.6 * mood + rng.normal(0, 1, n)), 1, 5).astype(int).astype(str) for q in fevs.ITEMS}
    )
    raw["agency"], raw["POSTWT"] = rng.choice(agencies, n), rng.uniform(1, 3, n).astype(str)
    looking = rng.random(n) < 1 / (1 + np.exp(1.2 + 0.9 * mood))
    raw["DLEAVING"] = np.where(looking, rng.choice(["C", "D"], n), rng.choice(["A", "B"], n))
    for column, labels in fevs.GROUPS.values():
        raw[column] = rng.choice(list(labels), n)
    return raw


def small(**changes: list) -> pd.DataFrame:
    base = {q: ["4", "2"] for q in fevs.ITEMS} | {"agency": ["AA", "AA"], "POSTWT": ["3", "1"], "DLEAVING": ["A", "D"]}
    return pd.DataFrame(base | {c: ["A", None] for c, _ in fevs.GROUPS.values()} | changes)


def test_percent_positive_uses_weights_and_leaves_out_do_not_know() -> None:
    df = fevs.clean(small(Q57=["X", "5"], Q71=["2", None]))
    got = fevs.positive(df, ["Q57", "Q71", "Q2"])
    assert got.to_dict() == {"Q57": 100.0, "Q71": 0.0, "Q2": 75.0}  # three of the four weighted people answered 4


def test_engagement_is_the_average_of_its_three_blocks() -> None:
    df = fevs.clean(small(**{q: ["5", "5"] for q in fevs.ENGAGEMENT["leaders"]}))
    s = fevs.scores(df)
    assert (s["leaders"], s["supervisors"], s["work_experience"]) == (100.0, 75.0, 75.0)
    assert s["engagement"] == pytest.approx(250 / 3) and s["satisfaction"] == 75.0


def test_leaving_shares_count_only_people_who_answered() -> None:
    df = fevs.clean(small(DLEAVING=[None, "D"]))
    assert fevs.leaving_shares(df) == {"staying": 0, "other": 0, "federal_job": 0, "outside_job": 100}
    assert len(fevs.features(df)) == 1 and fevs.features(df)["label"].tolist() == [1]


@pytest.mark.parametrize(
    ("changes", "message"),
    [
        ({"Q57": ["9", "4"]}, "outside 1 to 5"),
        ({"POSTWT": ["0", "1"]}, "no survey weight"),
        ({"DLEAVING": ["A", "Z"]}, "unknown answers"),
    ],
)
def test_unexpected_values_stop_the_run(changes, message) -> None:
    with pytest.raises(fevs.FEVSError, match=message):
        fevs.clean(small(**changes))


def test_scores_must_match_the_ones_opm_published() -> None:
    good = {y: {k: v + 0.9 for k, v in o.items()} for y, o in fevs.OFFICIAL.items()}
    assert fevs.check(good)["engagement_2024"] == {"opm": 73, "this_project": 73.9}
    good[2023]["satisfaction"] = 62.5
    with pytest.raises(fevs.FEVSError, match="satisfaction 2023: 62.5% against OPM's 64%"):
        fevs.check(good)


def test_small_agencies_and_small_counts_are_hidden() -> None:
    now = pd.concat([sheets(200, agencies=("AA",)), sheets(9, agencies=("BB",)), sheets(60, agencies=("CC",))], ignore_index=True)
    cc = now["agency"] == "CC"
    now.loc[cc, "DLEAVING"] = ["C"] * 9 + ["A"] * 51
    years = {2023: fevs.clean(sheets(200, 1, ("AA",))), 2024: fevs.clean(now)}
    t = fevs.agencies(years, {"AA": "United States Department of A"}).set_index("agency")
    assert list(t.index) == ["Department of A", "CC"]
    assert pd.isna(t.loc["CC", "another_job"]) and pd.isna(t.loc["CC", "engagement_change"])
    assert t.loc["Department of A", ["another_job", "engagement_change"]].notna().all()
    assert not {"federal_job", "outside_job", "staying", "other"} & set(t.columns)


def test_links_are_read_from_the_download_page() -> None:
    page = '<option value="/media/ab1/2024_opm_fevs_prdf_revised.zip">2024</option><a href="/media/x/other.zip">'
    assert fevs.links(page) == {2024: "https://www.opm.gov/media/ab1/2024_opm_fevs_prdf_revised.zip"}


def archive(path, raw: pd.DataFrame, year: int) -> None:
    with zipfile.ZipFile(path, "w") as z:
        z.writestr(f"{year}/data.csv", raw.to_csv(index=False))
        z.writestr(f"{year}/Codebook.xlsx", b"book")


@pytest.fixture
def source(monkeypatch, tmp_path):
    """OPM's site with two small surveys, whose scores stand in for the official ones."""
    raws = {2023: sheets(3000, 1), 2024: sheets(3000, 2, ("AA", "BB", "NEW"))}
    fetched = []

    def fetch(url, dest):
        fetched.append(url)
        if url == fevs.PAGE:
            dest.write_text(" ".join(f'"/media/k/{y}_opm_fevs_prdf.zip"' for y in raws))
        else:
            year = int(url.split("/")[-1][:4])
            archive(dest, raws[year], year)
        return dest

    monkeypatch.setattr(fevs, "fetch", fetch)
    monkeypatch.setattr(fevs, "_agency_names", lambda book: {"AA": "Agency A", "BB": "Agency B"})
    monkeypatch.setattr(fevs, "OFFICIAL", {y: {"engagement": fevs.scores(fevs.clean(r))["engagement"]} for y, r in raws.items()})
    return tmp_path / "raw", tmp_path / "out", fetched


def test_a_small_run_from_download_to_published_tables(source) -> None:
    base, out, fetched = source
    s = fevs.run(base=base, out=out)
    assert len(fetched) == 3 and not list(base.glob("*.zip")) and not list(base.glob("codebook*"))
    m = s["model"]
    assert (m["trained_on"], m["tested_on"], m["train_rows"], m["test_rows"]) == (2023, 2024, 3000, 3000)
    assert m["models"][m["chosen_model"]]["pr_auc"] > m["models"]["base_rate"]["pr_auc"] + 0.1
    assert not {"gender", "age", "race"} & set(m["features"])
    drivers = pd.read_parquet(out / "fevs_drivers.parquet")
    assert set(drivers["topic"]) == set(fevs.TOPICS) and (drivers["difference"] > 0).all()
    assert set(pd.read_parquet(out / "fevs_fairness.parquet")["group_type"]) == {"gender", "age", "race"}
    assert json.loads((out / "fevs_summary.json").read_text()) == s
    fevs.run(base=base, out=out)
    assert len(fetched) == 3  # the second run uses the cached answers


def test_source_problems_stop_before_anything_is_published(source, monkeypatch, tmp_path) -> None:
    base, out, _ = source
    with pytest.raises(fevs.FEVSError, match="no cached survey files"):
        fevs.run(download_first=False, base=base, out=out)
    monkeypatch.setattr(fevs, "links", lambda page: {2023: "https://www.opm.gov/media/k/2023_x.zip"})
    with pytest.raises(fevs.FEVSError, match="no 2024 data file"):
        fevs.run(base=base, out=out)
    archive(tmp_path / "bad.zip", sheets(20).drop(columns="Q57"), 2024)
    with pytest.raises(fevs.FEVSError, match=r"missing columns \['Q57'\]"):
        fevs.unpack(tmp_path / "bad.zip", 2024, tmp_path)
    with zipfile.ZipFile(tmp_path / "empty.zip", "w") as z:
        z.writestr("readme.txt", "x")
    with pytest.raises(fevs.FEVSError, match="expected one data file"):
        fevs.unpack(tmp_path / "empty.zip", 2024, tmp_path)

    def offline(url, dest):
        raise DownloadError("offline")

    monkeypatch.setattr(fevs, "fetch", offline)
    with pytest.raises(fevs.FEVSError, match="offline"):
        fevs.download(tmp_path / "other")
    assert not out.exists()


def test_agency_names_come_from_the_sheet_of_two_letter_codes(monkeypatch, tmp_path) -> None:
    book = tmp_path / "b.xlsx"
    with zipfile.ZipFile(book, "w") as z:
        z.writestr(
            "xl/workbook.xml",
            '<sheets><sheet name="Items" id="1"/><sheet name="Units &amp; more"/><sheet name="Codes"/></sheets>',
        )
    tables = {
        "Items": pd.DataFrame({"VARIABLE": ["Q1"]}),
        "Units & more": pd.DataFrame({"CODE": ["AA01"], "NAME": ["Unit"]}),
        "Codes": pd.DataFrame({"Code ": ["AA", None], "Name": ["Agency A ", None]}),
    }
    monkeypatch.setattr(fevs, "read_xlsx", lambda path, sheet: tables[sheet].copy())
    assert fevs._agency_names(book) == {"AA": "Agency A"}
    del tables["Codes"]
    tables["Codes"] = tables["Items"]
    with pytest.raises(fevs.FEVSError, match="no sheet of agency codes"):
        fevs._agency_names(book)


def test_published_results_match_opm_and_beat_guessing() -> None:
    s = json.loads((OUTPUTS / "fevs" / "fevs_summary.json").read_text())
    assert all(abs(v["opm"] - v["this_project"]) <= fevs.MAX_GAP for v in s["against_opm"].values())
    m = s["model"]
    assert m["chosen_minus_simple_pr_auc_ci"][0] > 0 and 0.9 < m["calibration_ratio"] < 1.1
