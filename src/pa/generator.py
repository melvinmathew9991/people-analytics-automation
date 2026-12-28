"""Seeded synthetic HRIS generator.

Simulates a multi-country company month by month and writes raw exports shaped like the source
systems an HR data team would receive (a Workday-style core HRIS, an iCIMS-style ATS, an LMS, a
performance tool, an engagement survey and payroll totals). Every effect it plants is written to
``ground_truth.json`` so each downstream model can be graded against a known answer.

All names, emails, phone numbers and ID numbers are fake and generated here. No real person's
data is used anywhere.
"""

from __future__ import annotations

import copy
import json
from collections.abc import Sequence
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd

from pa import manifest
from pa.config import (
    BUSINESS_UNITS,
    COUNTRIES,
    FAMILIES,
    INITIAL_LEVEL_MIX,
    LEVEL_STEP,
    LEVELS,
    RAW,
    REFERENCE_MONTHS,
    SOURCE_MIX,
    SOURCES,
    Planted,
    SimConfig,
)

FIRST = [
    "Aarav",
    "Diya",
    "Rohan",
    "Meera",
    "Vikram",
    "Ananya",
    "Karan",
    "Priya",
    "Arjun",
    "Kavya",
    "Liam",
    "Olivia",
    "Noah",
    "Emma",
    "Oliver",
    "Sophia",
    "Lukas",
    "Mia",
    "Jonas",
    "Lena",
    "Jan",
    "Zofia",
    "Piotr",
    "Maja",
    "Pablo",
    "Lucia",
    "Daan",
    "Sanne",
    "Wei",
    "Mei",
    "Ravi",
    "Neha",
]
LAST = [
    "Sharma",
    "Iyer",
    "Nair",
    "Reddy",
    "Gupta",
    "Menon",
    "Patel",
    "Rao",
    "Smith",
    "Jones",
    "Taylor",
    "Brown",
    "Muller",
    "Schmidt",
    "Weber",
    "Nowak",
    "Kowalski",
    "Garcia",
    "Lopez",
    "deVries",
    "Bakker",
    "Tan",
    "Lim",
    "Chen",
    "Das",
    "Joshi",
    "Pillai",
    "Khan",
]
NEW_HIRE_LEVEL_MIX = (0.38, 0.30, 0.18, 0.09, 0.04, 0.01)
# the simulated payroll system: its calendar and error rates
PAYROLL_CUTOFF_DAY = 25
PAYROLL_LATE_JOINER, PAYROLL_LATE_LEAVER = 0.01, 0.02
PAYROLL_STREAM = 7_001
FEMALE_BY_LEVEL = (0.48, 0.45, 0.42, 0.36, 0.30, 0.25)
TRUTH = "ground_truth.json"  # planted effects, settings and a hash of every export
COURSES = (
    "Data Privacy Essentials",
    "Code of Conduct",
    "Leading Teams",
    "Excel for Analysts",
    "Translation Memory Tools",
    "Negotiation Skills",
    "Python Basics",
    "Security Awareness",
)


def _band_mid(family: np.ndarray, level: np.ndarray) -> np.ndarray:
    base = np.array([FAMILIES[f][1] for f in FAMILY_NAMES])
    return np.asarray(base[family] * LEVEL_STEP ** (level - 1))


FAMILY_NAMES = tuple(FAMILIES)
NOTHING: Any = None  # an empty cell for np.where, whose type hints do not allow None
COUNTRY_MULT = np.array([c.pay_mult for c in COUNTRIES])
COUNTRY_FX = np.array([c.fx_to_eur for c in COUNTRIES])
COUNTRY_SHIFT = np.array([c.attrition_shift for c in COUNTRIES])
COUNTRY_SHARE = np.array([c.share for c in COUNTRIES]) / sum(c.share for c in COUNTRIES)


@dataclass(frozen=True)
class Batch:
    """People and hires first exported together, and the random stream their export details come from.

    The reference window is one batch; every later month is its own, so adding a month never changes earlier rows.
    """

    rng: np.random.Generator
    workers: int
    hires: slice
    transfers: slice


class Simulator:
    """Month-by-month simulation. State lives in numpy arrays indexed by internal row."""

    def __init__(self, cfg: SimConfig, planted: Planted) -> None:
        self.cfg = cfg
        self.p = planted
        self.rng = np.random.default_rng(cfg.seed)
        self.start = pd.Timestamp(cfg.start)
        self.months = pd.date_range(self.start, periods=cfg.months, freq="MS")
        self._build_org()
        self.state: dict[str, np.ndarray] = {}
        self.events: list[dict[str, Any]] = []
        self.reviews: list[tuple[int, int, int, pd.Timestamp]] = []
        self.surveys: list[tuple[int, pd.Timestamp, float]] = []
        self.training: list[tuple[int, str, pd.Timestamp, bool]] = []
        self.hires: list[dict[str, Any]] = []  # external hires, for the ATS
        self.transfers: list[dict[str, Any]] = []  # internal fills, for the ATS
        self.headcount: list[dict[str, Any]] = []
        self.next_wid = 100_001
        self.batches: list[Batch] = []

    # ---------------------------------------------------------------- org structure
    def _build_org(self) -> None:
        teams = []
        for bu in BUSINESS_UNITS:
            for ci, c in enumerate(COUNTRIES):
                teams.append((bu, ci, f"{bu} - {c.code}"))
        self.team_bu = np.array([BUSINESS_UNITS.index(t[0]) for t in teams])
        self.team_country = np.array([t[1] for t in teams])
        self.team_name = np.array([t[2] for t in teams])
        self.team_effect = self.rng.normal(0, self.p.team_sd, len(teams))
        # families allowed per business unit
        self.bu_families = {
            bi: [fi for fi, f in enumerate(FAMILY_NAMES) if bu in FAMILIES[f][0]] for bi, bu in enumerate(BUSINESS_UNITS)
        }
        bu_weight = np.array([0.30, 0.22, 0.14, 0.18, 0.08, 0.08])
        self.bu_weight = bu_weight / bu_weight.sum()

    def _team_for(self, bu: np.ndarray, country: np.ndarray) -> np.ndarray:
        return np.asarray(bu * len(COUNTRIES) + country)

    # ---------------------------------------------------------------- people
    def _new_people(self, n: int, month_idx: int, initial: bool) -> dict[str, np.ndarray]:
        r = self.rng
        country = r.choice(len(COUNTRIES), n, p=COUNTRY_SHARE)
        bu = r.choice(len(BUSINESS_UNITS), n, p=self.bu_weight)
        family = np.array([r.choice(self.bu_families[b]) for b in bu])
        mix = INITIAL_LEVEL_MIX if initial else NEW_HIRE_LEVEL_MIX
        level = r.choice(LEVELS, n, p=np.array(mix) / sum(mix))
        female = r.random(n) < np.array(FEMALE_BY_LEVEL)[level - 1]
        source = r.choice(len(SOURCES), n, p=np.array(SOURCE_MIX))
        ability = r.normal(0, 1, n) + np.where(source == 0, self.p.referral_hire_quality, 0.0)
        if initial:
            tenure = np.minimum(r.exponential(48, n).astype(int) + 1, 180)
            hire_month = month_idx - tenure
            since_promo = np.minimum(tenure, r.exponential(26, n).astype(int))
            last_promo = month_idx - since_promo
        else:
            hire_month = np.full(n, month_idx)
            last_promo = np.full(n, month_idx)
        age_at_hire = np.clip(21 + 3.2 * level + r.normal(0, 4, n), 20, 62)
        hire_year = self.start.year + (self.start.month - 1 + hire_month) / 12
        wid = np.arange(self.next_wid, self.next_wid + n)
        self.next_wid += n
        return {
            "wid": wid,
            "country": country,
            "bu": bu,
            "family": family,
            "level": level.astype(int),
            "team": self._team_for(bu, country),
            "female": female,
            "birth_year": (hire_year - age_at_hire).astype(int),
            "hire_month": hire_month.astype(int),
            "last_promo": last_promo.astype(int),
            "last_mgr": np.full(n, -999),
            "eng": r.normal(0, 1, n),
            "ability": ability,
            "frailty": r.normal(0, self.p.frailty_sd, n),
            "pay_noise": r.normal(0, 0.07, n),
            "source": np.where(initial, -1, source),
            "rating": np.where(initial, np.clip(np.round(3 + 0.8 * ability + r.normal(0, 0.6, n)), 1, 5), 0).astype(int),
            "active": np.ones(n, dtype=bool),
            "term_month": np.full(n, -1),
            "term_type": np.zeros(n, dtype="U12"),
            "regretted": np.zeros(n, dtype=bool),
            "manager": np.zeros(n, dtype=int),
        }

    def _append(self, people: dict[str, np.ndarray]) -> np.ndarray:
        if not self.state:
            self.state = people
            return np.arange(len(people["wid"]))
        start = len(self.state["wid"])
        for k, v in people.items():
            self.state[k] = np.concatenate([self.state[k], v])
        return np.arange(start, len(self.state["wid"]))

    def _gap(self, family: np.ndarray, level: np.ndarray) -> np.ndarray:
        keys = np.char.add(np.char.add(np.array(FAMILY_NAMES)[family], "|"), level.astype(str))
        return np.array([self.p.pay_gap_planted.get(k, self.p.pay_gap_default) for k in keys])

    def _pay_eur(self, idx: np.ndarray, m: int) -> np.ndarray:
        s = self.state
        tenure_y = np.clip((m - s["hire_month"][idx]) / 12, 0, 10)
        rating = np.where(s["rating"][idx] == 0, 3, s["rating"][idx])
        mid = _band_mid(s["family"][idx], s["level"][idx]) * COUNTRY_MULT[s["country"][idx]]
        log_adj = (
            0.025 * (tenure_y - 4)
            + 0.04 * (rating - 3)
            + s["pay_noise"][idx]
            - self._gap(s["family"][idx], s["level"][idx]) * s["female"][idx]
        )
        return np.asarray(mid * np.exp(log_adj))

    def compa(self, idx: np.ndarray, m: int) -> np.ndarray:
        s = self.state
        mid = _band_mid(s["family"][idx], s["level"][idx]) * COUNTRY_MULT[s["country"][idx]]
        return np.asarray(self.pay[idx] / mid)

    # ---------------------------------------------------------------- events
    def _event(self, idx: np.ndarray, when: pd.Timestamp | list[pd.Timestamp], kind: str, m: int) -> None:
        s = self.state
        whens = when if isinstance(when, list) else [when] * len(idx)
        for i, w in zip(idx, whens, strict=True):
            self.events.append(
                {
                    "wid": int(s["wid"][i]),
                    "date": w,
                    "event": kind,
                    "team": int(s["team"][i]),
                    "family": int(s["family"][i]),
                    "level": int(s["level"][i]),
                    "pay_eur": float(self.pay[i]),
                    "country": int(s["country"][i]),
                    "manager": int(s["manager"][i]),
                }
            )

    def _day_in(self, m: int, n: int) -> list[pd.Timestamp]:
        days = self.rng.integers(0, self.months[m].days_in_month, n)
        return [self.months[m] + pd.Timedelta(days=int(d)) for d in days]

    def _assign_managers(self, idx: np.ndarray) -> None:
        s = self.state
        active = np.where(s["active"])[0]
        seniors = active[s["level"][active] >= 4]
        for i in idx:
            pool = seniors[(s["team"][seniors] == s["team"][i]) & (seniors != i)]
            if len(pool) == 0:
                pool = seniors[(s["bu"][seniors] == s["bu"][i]) & (seniors != i)]
            s["manager"][i] = int(s["wid"][self.rng.choice(pool)]) if len(pool) else 0

    # ---------------------------------------------------------------- simulation
    def run(self) -> None:
        p, r = self.p, self.rng
        idx = self._append(self._new_people(self.cfg.n_initial, 0, initial=True))
        self.pay = self._pay_eur(idx, 0)
        self._assign_managers(idx)
        # historical promotions, then a migration record at the start of the simulation
        hist = idx[self.state["last_promo"][idx] > self.state["hire_month"][idx]]
        for i in hist:
            self._event(np.array([i]), self.months[0] + pd.DateOffset(months=int(self.state["last_promo"][i])), "Promotion", 0)
        self._event(idx, self.months[0], "Data Migration", 0)

        for m, month in enumerate(self.months):
            s = self.state
            active = np.where(s["active"])[0]
            cal = month.month
            self.headcount.append({"month": month, "start_headcount": len(active)})

            # manager changes and engagement drift
            mc = active[r.random(len(active)) < p.manager_change_monthly]
            if len(mc):
                self._assign_managers(mc)
                s["last_mgr"][mc] = m
                s["eng"][mc] -= 0.3
                self._event(mc, self._day_in(m, len(mc)), "Manager Change", m)
            s["eng"][active] = 0.97 * s["eng"][active] + r.normal(0, 0.24, len(active))

            # annual review in March
            if cal == 3:
                rated = active[(m - s["hire_month"][active]) >= 3]
                noise = r.normal(0, 0.6, len(rated))
                s["rating"][rated] = np.clip(
                    np.round(3 + 0.8 * s["ability"][rated] + 0.25 * s["eng"][rated] + noise), 1, 5
                ).astype(int)
                for i in rated:
                    self.reviews.append((int(s["wid"][i]), month.year - 1, int(s["rating"][i]), month + pd.Timedelta(days=14)))

            # April: promotions, then merit (pay recomputed for everyone)
            if cal == 4:
                elig = active[(s["level"][active] < 6) & (s["rating"][active] > 0)]
                z = (
                    p.promo_base
                    + p.promo_per_rating * (s["rating"][elig] - 3)
                    + 0.5 * ((m - s["last_promo"][elig]) >= 24)
                    - 0.4 * (s["level"][elig] >= 5)
                    + p.promo_female * s["female"][elig]
                )
                promo = elig[r.random(len(elig)) < 1 / (1 + np.exp(-z))]
                s["level"][promo] += 1
                s["last_promo"][promo] = m
                self.pay[active] = self._pay_eur(active, m)
                self._event(promo, month, "Promotion", m)
                self._event(np.setdiff1d(active, promo), month, "Merit", m)

            # internal transfers (filled through the ATS as internal requisitions)
            tr = active[r.random(len(active)) < p.transfer_annual / 12]
            for i in tr:
                options = [
                    t
                    for t in range(len(self.team_name))
                    if self.team_country[t] == s["country"][i]
                    and s["family"][i] in self.bu_families[self.team_bu[t]]
                    and t != s["team"][i]
                ]
                if options:
                    s["team"][i] = r.choice(options)
                    s["bu"][i] = self.team_bu[s["team"][i]]
            if len(tr):
                days = self._day_in(m, len(tr))
                self._event(tr, days, "Transfer", m)
                for i, d in zip(tr, days, strict=True):
                    self.transfers.append(
                        {
                            "wid": int(s["wid"][i]),
                            "date": d,
                            "team": int(s["team"][i]),
                            "family": int(s["family"][i]),
                            "level": int(s["level"][i]),
                            "pay_eur": float(self.pay[i]),
                        }
                    )

            # surveys (quarterly) and training
            if cal in (1, 4, 7, 10):
                resp = active[r.random(len(active)) < p.survey_response_rate]
                compa = self.compa(resp, m)
                score = (
                    3.5
                    + 0.6 * s["eng"][resp]
                    - 0.3 * ((m - s["last_mgr"][resp]) <= 6)
                    + 0.15 * np.clip((compa - 1) / 0.1, -2, 2)
                    + r.normal(0, 0.5, len(resp))
                )
                for i, sc in zip(resp, np.clip(np.round(score, 1), 1, 5), strict=True):
                    self.surveys.append((int(s["wid"][i]), month + pd.Timedelta(days=9), float(sc)))
            trained = active[r.random(len(active)) < 0.12]
            for i in trained:
                self.training.append(
                    (
                        int(s["wid"][i]),
                        str(r.choice(COURSES)),
                        month + pd.Timedelta(days=int(r.integers(0, 27))),
                        bool(r.random() < 0.88),
                    )
                )

            # exits
            tenure = m - s["hire_month"][active]
            compa = self.compa(active, m)
            z = (
                p.base_monthly_logit
                + p.low_pay_per_tenth * np.clip((1.0 - compa) / 0.1, -2, 3)
                + p.stagnation_36m * ((m - s["last_promo"][active]) >= 36)
                + p.manager_change_6m * ((m - s["last_mgr"][active]) <= 6)
                + p.engagement_per_sd * s["eng"][active]
                + p.first_year * (tenure < 12)
                + p.long_tenure_60m * (tenure >= 60)
                + p.april * (cal == 4)
                + p.january * (cal == 1)
                + p.source_referral_first_year * ((s["source"][active] == 0) & (tenure < 12))
                + p.source_agency_first_year * ((s["source"][active] == 2) & (tenure < 12))
                + COUNTRY_SHIFT[s["country"][active]]
                + self.team_effect[s["team"][active]]
                + s["frailty"][active]
            )
            vol = active[r.random(len(active)) < 1 / (1 + np.exp(-z))]
            inv_p = p.involuntary_monthly * np.where(
                s["rating"][active] == 1, p.involuntary_low_rating_mult, np.where(s["rating"][active] == 2, 2.0, 1.0)
            )
            inv = np.setdiff1d(active[r.random(len(active)) < inv_p], vol)
            for group, kind in ((vol, "Voluntary"), (inv, "Involuntary")):
                if len(group) == 0:
                    continue
                s["active"][group] = False
                s["term_month"][group] = m
                s["term_type"][group] = kind
                if kind == "Voluntary":
                    s["regretted"][group] = s["rating"][group] >= 4
                self._event(group, self._day_in(m, len(group)), "Termination", m)

            # external hires: backfill most exits plus growth
            n_active = int(s["active"].sum())
            needed = int(round(1.0 * (len(vol) + len(inv)) + r.poisson(self.cfg.annual_growth / 12 * n_active)))
            if needed > 0:
                new = self._new_people(needed, m, initial=False)
                nidx = self._append(new)
                self.pay = np.concatenate([self.pay, np.zeros(len(nidx))])
                self.pay[nidx] = self._pay_eur(nidx, m)
                self._assign_managers(nidx)
                days = self._day_in(m, len(nidx))
                self._event(nidx, days, "Hire", m)
                for i, d in zip(nidx, days, strict=True):
                    self.hires.append(
                        {
                            "wid": int(self.state["wid"][i]),
                            "date": d,
                            "team": int(self.state["team"][i]),
                            "family": int(self.state["family"][i]),
                            "level": int(self.state["level"][i]),
                            "source": SOURCES[self.state["source"][i]],
                            "pay_eur": float(self.pay[i]),
                        }
                    )
            self.headcount[-1]["end_headcount"] = int(self.state["active"].sum())
            self.headcount[-1]["voluntary_exits"] = int(len(vol))
            self.headcount[-1]["involuntary_exits"] = int(len(inv))
            self.headcount[-1]["hires"] = int(max(needed, 0))
            if m + 1 >= min(len(self.months), REFERENCE_MONTHS):
                self._close_batch(m)

    def _close_batch(self, m: int) -> None:
        first = not self.batches
        done = self.batches[-1] if self.batches else Batch(self.rng, 0, slice(0, 0), slice(0, 0))
        self.batches.append(
            Batch(
                # the reference batch carries on from the simulation's own stream, as it always has
                rng=copy.deepcopy(self.rng) if first else np.random.default_rng([self.cfg.seed, m]),
                workers=len(self.state["wid"]) - sum(b.workers for b in self.batches),
                hires=slice(done.hires.stop, len(self.hires)),
                transfers=slice(done.transfers.stop, len(self.transfers)),
            )
        )


# -------------------------------------------------------------------- exports
def _fake_identity(rng: np.random.Generator, n: int, prefix: str) -> pd.DataFrame:
    first = rng.choice(FIRST, n)
    last = rng.choice(LAST, n)
    tag = rng.integers(100, 999, n)
    return pd.DataFrame(
        {
            "name": [f"{a} {b}" for a, b in zip(first, last, strict=True)],
            "email": [f"{a.lower()}.{b.lower()}{t}@{prefix}.example.com" for a, b, t in zip(first, last, tag, strict=True)],
            "phone": [f"+00 {x:010d}" for x in rng.integers(0, 10**10, n)],
            "national_id": [f"FAKE{x:08d}" for x in rng.integers(0, 10**8, n)],
        }
    )


def export(sim: Simulator, out: Path) -> dict[str, Any]:
    out.mkdir(parents=True, exist_ok=True)
    s = sim.state
    ident = pd.concat([_fake_identity(b.rng, b.workers, "corp") for b in sim.batches], ignore_index=True)
    streams = [b.rng for b in sim.batches for _ in range(b.workers)]  # one per worker
    end = sim.months[-1] + pd.offsets.MonthEnd(0)

    def month_to_date(mi: np.ndarray) -> pd.Series:
        return pd.Series([sim.months[0] + pd.DateOffset(months=int(x)) for x in mi])

    ev = pd.DataFrame(sim.events)
    ev["date"] = pd.to_datetime(ev["date"])
    # an employee who leaves mid-month cannot have events dated after the leaving date
    term_all = ev[ev["event"] == "Termination"].set_index("wid")["date"]
    after = ev["wid"].map(term_all)
    ev = ev[(ev["event"] == "Termination") | after.isna() | (ev["date"] <= after)].reset_index(drop=True)
    sim.surveys = [x for x in sim.surveys if x[0] not in term_all.index or x[1] <= term_all[x[0]]]
    sim.training = [x for x in sim.training if x[0] not in term_all.index or x[2] <= term_all[x[0]]]
    first_dates = ev.groupby("wid")["date"].min()
    hire_dates = month_to_date(s["hire_month"])
    # exact hire dates for in-simulation hires
    hire_map = {h["wid"]: h["date"] for h in sim.hires}
    hire_dates = pd.Series(
        [
            hire_map.get(int(w), d + pd.Timedelta(days=int(r.integers(0, 27))))
            for w, d, r in zip(s["wid"], hire_dates, streams, strict=True)
        ]
    )
    term_ev = ev[ev["event"] == "Termination"].set_index("wid")["date"]
    workers = pd.DataFrame(
        {
            "Worker_ID": [f"W{w}" for w in s["wid"]],
            "Legal_Name": ident["name"],
            "Work_Email": ident["email"],
            "Phone": ident["phone"],
            "National_ID": ident["national_id"],
            "Gender": np.where(s["female"], "Female", "Male"),
            "Date_of_Birth": [
                f"{y}-{r.integers(1, 13):02d}-{r.integers(1, 29):02d}" for y, r in zip(s["birth_year"], streams, strict=True)
            ],
            "Hire_Date": hire_dates.dt.strftime("%Y-%m-%d"),
            "Termination_Date": [term_ev.get(int(w), pd.NaT) for w in s["wid"]],
            "Termination_Type": np.where(s["term_type"] == "", NOTHING, s["term_type"]),
            "Regretted": np.where(s["term_type"] == "", NOTHING, np.where(s["regretted"], "Y", "N")),
            "Legal_Entity": [COUNTRIES[c].entity for c in s["country"]],
            "Location_Country": [COUNTRIES[c].code for c in s["country"]],
            "Hire_Source": [SOURCES[x] if x >= 0 else "Pre-migration" for x in s["source"]],
        }
    )
    workers["Termination_Date"] = pd.to_datetime(workers["Termination_Date"]).dt.strftime("%Y-%m-%d")
    del first_dates

    jh = ev.copy()
    jh["Worker_ID"] = "W" + jh["wid"].astype(str)
    jh["Effective_Date"] = pd.to_datetime(jh["date"]).dt.strftime("%Y-%m-%d")
    jh["Event"] = jh["event"]
    jh["Org_Unit"] = sim.team_name[jh["team"]]
    jh["Business_Unit"] = np.array(BUSINESS_UNITS)[sim.team_bu[jh["team"]]]
    jh["Job_Family"] = np.array(FAMILY_NAMES)[jh["family"]]
    jh["Job_Level"] = "L" + jh["level"].astype(str)
    jh["Currency"] = [COUNTRIES[c].currency for c in jh["country"]]
    jh["Base_Pay_Annual"] = (jh["pay_eur"] / COUNTRY_FX[jh["country"]]).round(0)
    jh["Manager_ID"] = np.where(jh["manager"] > 0, "W" + jh["manager"].astype(str), None)
    jh["FTE"] = 1.0
    # stable sort: same-day events keep the order they happened in, so Event_ID is a true sequence
    jh = jh.sort_values(["Worker_ID", "Effective_Date"], kind="stable").reset_index(drop=True)
    jh.insert(0, "Event_ID", [f"E{i:07d}" for i in range(len(jh))])
    jh = jh[
        [
            "Event_ID",
            "Worker_ID",
            "Effective_Date",
            "Event",
            "Org_Unit",
            "Business_Unit",
            "Job_Family",
            "Job_Level",
            "Base_Pay_Annual",
            "Currency",
            "Manager_ID",
            "FTE",
        ]
    ]

    reviews = pd.DataFrame(sim.reviews, columns=["wid", "Review_Year", "Rating", "Review_Date"])
    reviews.insert(0, "Worker_ID", "W" + reviews.pop("wid").astype(str))
    reviews["Review_Date"] = reviews["Review_Date"].dt.strftime("%Y-%m-%d")
    surveys = pd.DataFrame(sim.surveys, columns=["wid", "Survey_Date", "Engagement_Score"])
    surveys.insert(0, "Response_ID", [f"R{i:07d}" for i in range(len(surveys))])
    surveys.insert(1, "Worker_ID", "W" + surveys.pop("wid").astype(str))
    surveys["Survey_Date"] = surveys["Survey_Date"].dt.strftime("%Y-%m-%d")
    lms = pd.DataFrame(sim.training, columns=["wid", "Course", "Assigned_Date", "Completed"])
    lms.insert(0, "Worker_ID", "W" + lms.pop("wid").astype(str))
    lms["Assigned_Date"] = lms["Assigned_Date"].dt.strftime("%Y-%m-%d")

    reqs, apps = _ats(sim)
    fx = pd.DataFrame(
        {"Currency": [c.currency for c in COUNTRIES], "EUR_Rate": [c.fx_to_eur for c in COUNTRIES]}
    ).drop_duplicates()
    ranges = []
    for fi, fam in enumerate(FAMILY_NAMES):
        for lv in LEVELS:
            for c in COUNTRIES:
                mid = float(_band_mid(np.array([fi]), np.array([lv]))[0]) * c.pay_mult / c.fx_to_eur
                ranges.append(
                    {
                        "Job_Family": fam,
                        "Job_Level": f"L{lv}",
                        "Country": c.code,
                        "Currency": c.currency,
                        "Range_Min": round(mid * 0.8),
                        "Range_Mid": round(mid),
                        "Range_Max": round(mid * 1.2),
                    }
                )
    pay_ranges = pd.DataFrame(ranges)

    payroll = _payroll(workers, sim.months, sim.cfg.seed)

    truth = {
        "simulation": asdict(sim.cfg),
        "planted": asdict(sim.p),
        "end_date": str(end.date()),
        "monthly": [{**h, "month": str(h["month"].date())} for h in sim.headcount],
        "pay_gap_note": "Log-pay gap for women within family|level after controlling for country, tenure and rating.",
        "defects": [],
    }
    if sim.cfg.inject_defects:
        workers, jh, reviews, apps, payroll, truth["defects"] = _inject_defects(workers, jh, reviews, apps, payroll)

    files = {
        "hris_workers.csv": workers,
        "hris_job_history.csv": jh,
        "perf_reviews.csv": reviews,
        "survey_responses.csv": surveys,
        "lms_completions.csv": lms,
        "ats_requisitions.csv": reqs,
        "ats_applications.csv": apps,
        "payroll_headcount.csv": payroll,
        "fx_rates.csv": fx,
        "hris_pay_ranges.csv": pay_ranges,
    }
    new = out / ".new"  # nothing in ``out`` is replaced before every file is complete and its hash is recorded
    new.mkdir(exist_ok=True)
    for name, df in files.items():
        df.to_csv(new / name, index=False)
    truth["files"] = manifest.hashes(new, files)
    (out / TRUTH).write_text(json.dumps(truth, indent=2, default=str))
    for name in files:
        (new / name).replace(out / name)
    new.rmdir()
    return truth


def simulation(raw: Path, present: Sequence[str]) -> SimConfig | None:
    """The settings behind the exports in ``raw``, or None if any of them was not written by this module, or was changed since."""
    record = raw / TRUTH
    if not present or not record.exists():
        return None
    truth = json.loads(record.read_text())
    known: dict[str, str] = truth.get("files", {})
    if any(known.get(name) != digest for name, digest in manifest.hashes(raw, present).items()):
        return None
    return SimConfig(**truth["simulation"])


def _ats(sim: Simulator) -> tuple[pd.DataFrame, pd.DataFrame]:
    cost_fixed = {"Job board": 600, "LinkedIn": 900, "Referral": 1_000, "Careers site": 150, "Campus": 400}
    ttf_shift = {"Agency": -8, "Referral": -5, "Campus": 15, "Job board": 4, "LinkedIn": 0, "Careers site": 6}
    req_rows: list[dict[str, Any]] = []
    app_rows: list[dict[str, Any]] = []
    rid = 1
    filled = [
        (h, b.rng)
        for b in sim.batches
        for h in [dict(h, internal=False) for h in sim.hires[b.hires]]
        + [dict(t, internal=True, source="Internal") for t in sim.transfers[b.transfers]]
    ]
    apps_from = {id(b.rng): 0 for b in sim.batches}  # applications per stream, for the candidates' made-up identities
    for h, r in filled:
        before = len(app_rows)
        ttf = max(10, int(25 + 6 * h["level"] + ttf_shift.get(h["source"], 0) + r.gamma(2.0, 6.0)))
        opened = h["date"] - pd.Timedelta(days=ttf + int(r.integers(7, 21)))  # offer then notice period
        accepted = h["date"] - pd.Timedelta(days=int(r.integers(7, 21)))
        cost = 500 + (0.15 * h["pay_eur"] if h["source"] == "Agency" else cost_fixed.get(h["source"], 0))
        req = f"REQ{rid:06d}"
        rid += 1
        req_rows.append(
            {
                "Req_ID": req,
                "Opened_Date": opened,
                "Filled_Date": accepted,
                "Status": "Filled",
                "Org_Unit": sim.team_name[h["team"]],
                "Job_Family": FAMILY_NAMES[h["family"]],
                "Job_Level": f"L{h['level']}",
                "Hiring_Cost_EUR": round(cost, 0),
                "Internal_Fill": h["internal"],
            }
        )
        n_apps = 1 + (r.poisson(6) if h["internal"] else r.poisson(22 + 8 * (h["level"] <= 2)))
        hired_pos = 0
        for a in range(n_apps):
            hired = a == hired_pos
            if hired:
                stage = "Hired"
            else:
                u = r.random()
                stage = "Applied" if u < 0.62 else "Screen" if u < 0.82 else "Interview" if u < 0.95 else "Offer Declined"
            app_rows.append(
                {
                    "Req_ID": req,
                    "Candidate_ID": f"C{len(app_rows):07d}",
                    "Source": h["source"] if hired else ("Internal" if h["internal"] else str(r.choice(SOURCES))),
                    "Applied_Date": opened + pd.Timedelta(days=int(r.integers(1, max(2, ttf - 5)))),
                    "Final_Stage": stage,
                    "Hired_Worker_ID": f"W{h['wid']}" if hired else None,
                }
            )
        apps_from[id(r)] += len(app_rows) - before
    # open and cancelled requisitions near the end of the period
    # they change from month to month, so beyond the reference window they must not share a hire's stream
    r = sim.batches[0].rng if len(sim.batches) == 1 else np.random.default_rng([sim.cfg.seed, len(sim.months), 1])
    for _ in range(int(len(req_rows) * 0.04)):
        opened = sim.months[-1] - pd.Timedelta(days=int(r.integers(0, 75)))
        status = "Open" if r.random() < 0.7 else "Cancelled"
        team = int(r.integers(0, len(sim.team_name)))
        fam = FAMILY_NAMES[r.choice(sim.bu_families[sim.team_bu[team]])]
        req = f"REQ{rid:06d}"
        rid += 1
        req_rows.append(
            {
                "Req_ID": req,
                "Opened_Date": opened,
                "Filled_Date": None,
                "Status": status,
                "Org_Unit": sim.team_name[team],
                "Job_Family": fam,
                "Job_Level": f"L{int(r.integers(1, 4))}",
                "Hiring_Cost_EUR": 500.0,
                "Internal_Fill": False,
            }
        )
    reqs = pd.DataFrame(req_rows)
    apps = pd.DataFrame(app_rows)
    ident = pd.concat([_fake_identity(b.rng, apps_from[id(b.rng)], "mail") for b in sim.batches], ignore_index=True)
    apps.insert(2, "Candidate_Name", ident["name"])
    apps.insert(3, "Candidate_Email", ident["email"])
    for c in ("Opened_Date", "Filled_Date"):
        reqs[c] = pd.to_datetime(reqs[c]).dt.strftime("%Y-%m-%d")
    apps["Applied_Date"] = pd.to_datetime(apps["Applied_Date"]).dt.strftime("%Y-%m-%d")
    apps.insert(0, "Application_ID", [f"A{i:07d}" for i in range(len(apps))])
    return reqs, apps


def _payroll(workers: pd.DataFrame, months: pd.DatetimeIndex, seed: int) -> pd.DataFrame:
    """Paid headcount per legal entity, from a payroll system with its own calendar and its own mistakes.

    People who join after the cut-off are first paid the next month. On top of that, a few joiners are set up a month late
    and a few leavers are paid a month too long. The draws use their own stream, one pair per worker, so they change nothing else.
    """
    hire, term = pd.to_datetime(workers["Hire_Date"]), pd.to_datetime(workers["Termination_Date"])
    draw = np.random.default_rng([seed, PAYROLL_STREAM]).random((len(workers), 2))
    first = (
        hire.dt.to_period("M") + (hire.dt.day > PAYROLL_CUTOFF_DAY).astype(int) + (draw[:, 0] < PAYROLL_LATE_JOINER).astype(int)
    )
    stop = term.dt.to_period("M") + (draw[:, 1] < PAYROLL_LATE_LEAVER).astype(int)  # first month without pay
    rows = []
    for m in months.to_period("M"):
        paid = (first <= m) & (stop.isna() | (stop > m))
        counts = workers.loc[paid, "Legal_Entity"].value_counts()
        for ent, c in counts.items():
            rows.append({"Pay_Period": m.end_time.strftime("%Y-%m-%d"), "Legal_Entity": ent, "Paid_Headcount": int(c)})
    return pd.DataFrame(rows)


def _inject_defects(
    workers: pd.DataFrame,
    jh: pd.DataFrame,
    reviews: pd.DataFrame,
    apps: pd.DataFrame,
    payroll: pd.DataFrame,
) -> tuple[pd.DataFrame, pd.DataFrame, pd.DataFrame, pd.DataFrame, pd.DataFrame, list[str]]:
    """Plant known data-quality defects so the quality checks can be proven to catch them."""
    defects = []
    workers = pd.concat([workers, workers.iloc[[5]]], ignore_index=True)
    defects.append("duplicate_worker")
    i = workers.index[workers["Termination_Date"].notna()][0]
    workers.loc[i, "Termination_Date"] = "2000-01-01"
    defects.append("termination_before_hire")
    jh.loc[10, "Base_Pay_Annual"] = -1
    defects.append("non_positive_pay")
    reviews.loc[3, "Rating"] = 7
    defects.append("rating_out_of_range")
    apps.loc[2, "Req_ID"] = "REQ999999"
    defects.append("application_unknown_req")
    payroll.loc[0, "Paid_Headcount"] += 25
    defects.append("payroll_mismatch")
    return workers, jh, reviews, apps, payroll, defects


def generate(cfg: SimConfig | None = None, planted: Planted | None = None, out: Path = RAW) -> dict[str, Any]:
    sim = Simulator(cfg or SimConfig(), planted or Planted())
    sim.run()
    return export(sim, out)
