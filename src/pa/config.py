"""Central configuration: paths, seeds and the reference structure of the synthetic company."""

from __future__ import annotations

import os
import secrets
import tomllib
import warnings
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path
from typing import Any

import pandas as pd

ROOT = Path(__file__).resolve().parents[2]
DATA = ROOT / "data"
RAW = DATA / "raw"
CLEAN = DATA / "clean"
RESTRICTED = DATA / "restricted"
WAREHOUSE = DATA / "warehouse" / "people.duckdb"
OUTPUTS = DATA / "outputs"
POWERBI = DATA / "powerbi"
FAILED_RUN = DATA / "failed_run"  # quality report of a run that was not published
RUNS = DATA / "runs"  # one folder per published run: manifest and saved model
SQL_DIR = ROOT / "sql"
SETTINGS_FILE = ROOT / "config" / "settings.toml"


def load_settings(path: Path = SETTINGS_FILE) -> dict[str, Any]:
    """Run and model settings. A smaller minimum group size than 10 is refused: it is a privacy promise, not a preference."""
    settings = tomllib.loads(path.read_text(encoding="utf-8"))
    if settings["privacy"]["min_cell"] < 10:
        raise ValueError(f"{path}: privacy.min_cell must be 10 or more")
    return settings


SETTINGS = load_settings()

MIN_CELL: int = SETTINGS["privacy"]["min_cell"]  # small-cell suppression threshold; the rule is in suppress.py
REFERENCE_MONTHS = 60  # length of the frozen seed 42 reference run, October 2021 to September 2026


@dataclass(frozen=True)
class Country:
    code: str
    entity: str
    currency: str
    fx_to_eur: float
    pay_mult: float  # cost-of-labour multiplier vs the EUR reference band
    share: float  # share of the workforce
    attrition_shift: float  # log-odds shift of the monthly exit hazard


COUNTRIES: tuple[Country, ...] = (
    Country("IN", "PA India Pvt Ltd", "INR", 0.0108, 0.32, 0.38, 0.25),
    Country("GB", "PA UK Ltd", "GBP", 1.17, 1.05, 0.14, 0.0),
    Country("DE", "PA Deutschland GmbH", "EUR", 1.0, 1.10, 0.10, -0.2),
    Country("US", "PA Inc", "USD", 0.92, 1.35, 0.12, 0.1),
    Country("PL", "PA Polska Sp. z o.o.", "PLN", 0.23, 0.55, 0.10, 0.05),
    Country("ES", "PA Iberia SL", "EUR", 1.0, 0.80, 0.06, 0.0),
    Country("NL", "PA Netherlands BV", "EUR", 1.0, 1.08, 0.05, -0.1),
    Country("SG", "PA Singapore Pte Ltd", "SGD", 0.68, 1.00, 0.05, 0.1),
)

BUSINESS_UNITS: tuple[str, ...] = (
    "Language Services",
    "Technology",
    "Sales",
    "Operations",
    "Finance",
    "People",
)

# Job family -> business units it lives in, and its EUR reference band midpoint at level 1.
FAMILIES: dict[str, tuple[tuple[str, ...], float]] = {
    "Linguistics": (("Language Services", "Operations"), 34_000.0),
    "Engineering": (("Technology",), 48_000.0),
    "Sales": (("Sales",), 40_000.0),
    "Operations": (("Operations", "Language Services"), 32_000.0),
    "Corporate": (("Finance", "People"), 38_000.0),
}
LEVELS = (1, 2, 3, 4, 5, 6)
LEVEL_STEP = 1.22  # band midpoint grows ~22% per level
INITIAL_LEVEL_MIX = (0.24, 0.27, 0.22, 0.15, 0.08, 0.04)

SOURCES = ("Referral", "Job board", "Agency", "Careers site", "Campus", "LinkedIn")
SOURCE_MIX = (0.18, 0.22, 0.14, 0.18, 0.08, 0.20)


@dataclass(frozen=True)
class SimConfig:
    seed: int = 42
    n_initial: int = 7_700
    months: int = REFERENCE_MONTHS
    start: str = "2021-10-01"  # first simulated month
    annual_growth: float = 0.012
    teams_per_bu_country: int = 1
    inject_defects: bool = False


@dataclass
class Planted:
    """Every effect the generator plants. Written to ground_truth.json; models are graded against it.

    Attrition coefficients are on the log-odds scale of a monthly voluntary-exit hazard. Because the
    monthly rate is small (~1%), log-odds ~ log-hazard, so Cox log-hazard-ratios should land close.
    """

    base_monthly_logit: float = -4.95
    low_pay_per_tenth: float = 0.35  # per 0.1 of compa-ratio below 1.0 (and symmetric above)
    stagnation_36m: float = 0.45  # 36+ months since last promotion
    manager_change_6m: float = 0.55
    engagement_per_sd: float = -0.35  # latent engagement (observed only through a noisy survey)
    first_year: float = 0.40
    long_tenure_60m: float = -0.30
    april: float = 0.35
    january: float = 0.20
    source_referral_first_year: float = -0.35
    source_agency_first_year: float = 0.30
    frailty_sd: float = 0.6  # unobserved individual heterogeneity
    team_sd: float = 0.3  # unobserved team (manager) effect
    involuntary_monthly: float = 0.0012
    involuntary_low_rating_mult: float = 4.0
    # Pay: log-pay gap for women within a job category (family x level). Default applies elsewhere.
    pay_gap_default: float = 0.010
    pay_gap_planted: dict[str, float] = field(
        default_factory=lambda: {"Sales|3": 0.075, "Sales|4": 0.070, "Engineering|4": 0.060}
    )
    female_share: float = 0.42
    # Promotion: log-odds penalty for women at the annual cycle (planted mobility gap).
    promo_female: float = -0.30
    promo_base: float = -2.4
    promo_per_rating: float = 0.75
    transfer_annual: float = 0.03
    manager_change_monthly: float = 0.0075
    survey_response_rate: float = 0.75
    referral_hire_quality: float = 0.25  # referral hires: +0.25 sd ability


def months_through(last: str, today: date | None = None) -> int:
    """Length of a window that starts where the reference run does and ends at ``last``: YYYY-MM, or the latest full month."""
    current = pd.Period(today or date.today(), freq="M")
    try:
        end = current - 1 if last == "latest" else pd.Period(last, freq="M")
    except ValueError as exc:
        raise ValueError(f"month must be YYYY-MM or 'latest', not {last!r}") from exc
    if end >= current:
        raise ValueError(f"{end} is not over yet; the latest full month is {current - 1}")
    first = pd.Period(SimConfig.start, freq="M")
    months = int((end.year - first.year) * 12 + end.month - first.month + 1)
    if months < REFERENCE_MONTHS:
        raise ValueError(f"the window must end in {first + REFERENCE_MONTHS - 1} or later")
    return months


def hmac_key() -> bytes:
    """Pseudonymisation key from PA_HMAC_KEY. Never committed. Falls back to a per-run random key."""
    key = os.environ.get("PA_HMAC_KEY")
    if key:
        return key.encode()
    warnings.warn(
        "PA_HMAC_KEY not set: using a random per-run key, so pseudonyms will differ between runs.",
        stacklevel=2,
    )
    return secrets.token_bytes(32)
