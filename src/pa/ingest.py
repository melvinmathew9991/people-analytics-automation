"""Ingestion: schema contract, row-level issue report, pseudonymisation and the protected-attribute split.

This module is the PII boundary. Everything it writes to ``data/clean`` is free of direct
identifiers; protected attributes go to ``data/restricted`` and are read only by the pay-equity and
fairness modules. Rows that break the contract are quarantined (in ``data/restricted``, because they
still hold identifiers) and every issue is reported with its file, line and column.
"""

from __future__ import annotations

import hashlib
import hmac
import json
import re
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import pandas as pd

from pa.config import CLEAN, RAW, RESTRICTED, hmac_key

DIRECT_IDENTIFIERS = {
    "Legal_Name",
    "Work_Email",
    "Phone",
    "National_ID",
    "Date_of_Birth",
    "Candidate_Name",
    "Candidate_Email",
}
PROTECTED = {"Gender"}
ID_COLUMNS = {"Worker_ID", "Manager_ID", "Hired_Worker_ID"}
_EMAIL = re.compile(r"[^@\s]+@[^@\s]+\.[a-z]{2,}")
_RAW_WORKER = re.compile(r"^W\d{6}$")


class IngestError(RuntimeError):
    """Raised when a source file is missing or unreadable."""


@dataclass(frozen=True)
class Col:
    kind: str  # "str", "date", "int", "float", "bool"
    nullable: bool = False
    check: Callable[[pd.Series], pd.Series] | None = None  # returns True where the value is valid
    why: str = ""


def _in(values: set[str]) -> Callable[[pd.Series], pd.Series]:
    return lambda s: s.isin(values)


LEVELS = {f"L{i}" for i in range(1, 7)}
SCHEMAS: dict[str, dict[str, Col]] = {
    "hris_workers.csv": {
        "Worker_ID": Col("str"),
        "Gender": Col("str", check=_in({"Female", "Male"})),
        "Hire_Date": Col("date"),
        "Termination_Date": Col("date", nullable=True),
        "Termination_Type": Col("str", nullable=True, check=_in({"Voluntary", "Involuntary"})),
        "Regretted": Col("str", nullable=True, check=_in({"Y", "N"})),
        "Legal_Entity": Col("str"),
        "Location_Country": Col("str"),
        "Hire_Source": Col("str"),
        "Date_of_Birth": Col("date"),
    },
    "hris_job_history.csv": {
        "Event_ID": Col("str"),
        "Worker_ID": Col("str"),
        "Effective_Date": Col("date"),
        "Event": Col("str"),
        "Org_Unit": Col("str"),
        "Business_Unit": Col("str"),
        "Job_Family": Col("str"),
        "Job_Level": Col("str", check=_in(LEVELS)),
        "Currency": Col("str"),
        "Manager_ID": Col("str", nullable=True),
        "Base_Pay_Annual": Col("float", check=lambda s: s > 0, why="pay must be positive"),
        "FTE": Col("float", check=lambda s: (s > 0) & (s <= 1)),
    },
    "perf_reviews.csv": {
        "Worker_ID": Col("str"),
        "Review_Year": Col("int"),
        "Review_Date": Col("date"),
        "Rating": Col("int", check=lambda s: s.between(1, 5), why="rating must be 1-5"),
    },
    "survey_responses.csv": {
        "Response_ID": Col("str"),
        "Worker_ID": Col("str"),
        "Survey_Date": Col("date"),
        "Engagement_Score": Col("float", check=lambda s: s.between(1, 5)),
    },
    "lms_completions.csv": {
        "Worker_ID": Col("str"),
        "Course": Col("str"),
        "Assigned_Date": Col("date"),
        "Completed": Col("bool"),
    },
    "ats_requisitions.csv": {
        "Req_ID": Col("str"),
        "Opened_Date": Col("date"),
        "Filled_Date": Col("date", nullable=True),
        "Status": Col("str", check=_in({"Filled", "Open", "Cancelled"})),
        "Org_Unit": Col("str"),
        "Job_Family": Col("str"),
        "Job_Level": Col("str", check=_in(LEVELS)),
        "Hiring_Cost_EUR": Col("float", check=lambda s: s >= 0),
        "Internal_Fill": Col("bool"),
    },
    "ats_applications.csv": {
        "Application_ID": Col("str"),
        "Req_ID": Col("str"),
        "Candidate_ID": Col("str"),
        "Source": Col("str"),
        "Applied_Date": Col("date"),
        "Final_Stage": Col("str"),
        "Hired_Worker_ID": Col("str", nullable=True),
    },
    "payroll_headcount.csv": {
        "Pay_Period": Col("date"),
        "Legal_Entity": Col("str"),
        "Paid_Headcount": Col("int"),
    },
    "fx_rates.csv": {"Currency": Col("str"), "EUR_Rate": Col("float", check=lambda s: s > 0)},
    "hris_pay_ranges.csv": {
        "Job_Family": Col("str"),
        "Job_Level": Col("str", check=_in(LEVELS)),
        "Country": Col("str"),
        "Currency": Col("str"),
        "Range_Min": Col("float"),
        "Range_Mid": Col("float", check=lambda s: s > 0),
        "Range_Max": Col("float"),
    },
}
KEYS = {
    "hris_workers.csv": ["Worker_ID"],
    "hris_job_history.csv": ["Event_ID"],
    "survey_responses.csv": ["Response_ID"],
    "ats_requisitions.csv": ["Req_ID"],
    "ats_applications.csv": ["Application_ID"],
    "perf_reviews.csv": ["Worker_ID", "Review_Year"],
}


def pseudonym(key: bytes, value: object) -> object:
    """Keyed HMAC-SHA256 pseudonym, 16 hex characters. Null stays null."""
    if value is None or (isinstance(value, float) and pd.isna(value)):
        return None
    return hmac.new(key, str(value).encode(), hashlib.sha256).hexdigest()[:16]


def _coerce(df: pd.DataFrame, col: str, spec: Col) -> tuple[pd.Series, pd.Series, pd.Series]:
    raw = df[col]
    missing = raw.isna() | (raw.astype(str).str.strip() == "")
    if spec.kind == "date":
        val = pd.to_datetime(raw, errors="coerce", format="%Y-%m-%d")
    elif spec.kind in ("int", "float"):
        val = pd.to_numeric(raw, errors="coerce")
    elif spec.kind == "bool":
        val = raw.map({True: True, False: False, "True": True, "False": False})
    else:
        val = raw.astype("string")
    bad_type = ~missing & val.isna()
    return val, missing, bad_type


def validate(df: pd.DataFrame, name: str) -> tuple[pd.DataFrame, list[dict[str, Any]]]:
    """Coerce types and return (typed frame, issues). Never drops rows; the caller decides."""
    schema = SCHEMAS[name]
    issues: list[dict[str, Any]] = []
    absent = [c for c in schema if c not in df.columns]
    if absent:
        raise IngestError(f"{name}: missing required columns {absent}")
    out = df.copy()
    for col, spec in schema.items():
        val, missing, bad_type = _coerce(df, col, spec)
        out[col] = val
        problems = [("missing value", missing & ~spec.nullable), ("wrong type", bad_type)]
        if spec.check is not None:
            ok = val.isna() | spec.check(val).fillna(False).astype(bool)
            problems.append((spec.why or "value out of range", ~ok))
        for label, mask in problems:
            for i in df.index[mask.to_numpy()]:
                issues.append(
                    {
                        "file": name,
                        "line": int(i) + 2,
                        "column": col,
                        "problem": label,
                        "value": None if col in DIRECT_IDENTIFIERS else str(df.at[i, col]),
                    }
                )
    if name in KEYS:
        dup = out.duplicated(KEYS[name], keep="first")
        for i in out.index[dup.to_numpy()]:
            issues.append(
                {"file": name, "line": int(i) + 2, "column": "+".join(KEYS[name]), "problem": "duplicate key", "value": None}
            )
    if name == "hris_workers.csv":
        bad = out["Termination_Date"].notna() & (out["Termination_Date"] < out["Hire_Date"])
        for i in out.index[bad.to_numpy()]:
            issues.append(
                {
                    "file": name,
                    "line": int(i) + 2,
                    "column": "Termination_Date",
                    "problem": "termination before hire",
                    "value": str(df.at[i, "Termination_Date"]),
                }
            )
    return out, issues


def assert_no_identifiers(df: pd.DataFrame, where: str) -> None:
    """Fail loudly if a direct identifier, raw worker ID or email-shaped value is present."""
    bad_cols = DIRECT_IDENTIFIERS & set(df.columns)
    if bad_cols:
        raise AssertionError(f"{where}: direct identifier columns present: {sorted(bad_cols)}")
    for col in df.columns:
        if df[col].dtype == object or str(df[col].dtype).startswith("string"):
            sample = df[col].dropna().astype(str).head(2_000)
            if sample.str.fullmatch(_RAW_WORKER).any():
                raise AssertionError(f"{where}: raw worker IDs found in column {col}")
            if sample.str.contains(_EMAIL).any():
                raise AssertionError(f"{where}: email-shaped values found in column {col}")


def count_issues(issues: list[dict[str, Any]]) -> dict[str, int]:
    """Number of issues per 'file: problem'."""
    counts: dict[str, int] = {}
    for issue in issues:
        k = f"{issue['file']}: {issue['problem']}"
        counts[k] = counts.get(k, 0) + 1
    return counts


def run(raw: Path = RAW, clean: Path = CLEAN, restricted: Path = RESTRICTED, key: bytes | None = None) -> dict[str, Any]:
    key = key or hmac_key()
    clean.mkdir(parents=True, exist_ok=True)
    restricted.mkdir(parents=True, exist_ok=True)
    for old in restricted.glob("quarantine_*.csv"):
        old.unlink()  # rows refused last time: this intake replaces them
    all_issues: list[dict[str, Any]] = []
    rows: dict[str, int] = {}
    for name in SCHEMAS:
        path = raw / name
        if not path.exists():
            raise IngestError(f"source file not found: {path}")
        df = pd.read_csv(path, dtype=str, keep_default_na=False, na_values=[""])
        typed, issues = validate(df, name)
        all_issues += issues
        bad_lines = {int(x["line"]) - 2 for x in issues}
        if bad_lines:
            df.loc[sorted(bad_lines)].to_csv(restricted / f"quarantine_{name}", index=False)
        typed = typed.drop(index=sorted(bad_lines))
        rows[name] = len(typed)
        stem = name.removesuffix(".csv")
        if name == "hris_workers.csv":
            prot = pd.DataFrame(
                {
                    "pid": [pseudonym(key, v) for v in typed["Worker_ID"]],
                    "gender": typed["Gender"].astype(str).to_numpy(),
                    "birth_year": typed["Date_of_Birth"].dt.year.to_numpy(),
                }
            )
            prot.to_parquet(restricted / "protected.parquet", index=False)
            typed = typed.drop(columns=list(PROTECTED))
        for col in ID_COLUMNS & set(typed.columns):
            typed[col] = [pseudonym(key, v) for v in typed[col]]
        if "Candidate_ID" in typed.columns:
            typed["Candidate_ID"] = [pseudonym(key, v) for v in typed["Candidate_ID"]]
        # an allow-list: identifiers and any column nobody asked for stop here
        typed = typed[[c for c in typed.columns if c in SCHEMAS[name] and c not in DIRECT_IDENTIFIERS]]
        typed = typed.rename(columns={"Worker_ID": "pid", "Manager_ID": "manager_pid", "Hired_Worker_ID": "hired_pid"})
        typed.columns = [c.lower() for c in typed.columns]
        assert_no_identifiers(typed, stem)
        typed.to_parquet(clean / f"{stem}.parquet", index=False)
    report = {
        "rows_loaded": rows,
        "issue_count": len(all_issues),
        "issues_by_problem": count_issues(all_issues),  # over every issue; only the first 500 are listed
        "issues": all_issues[:500],
    }
    (clean / "ingest_report.json").write_text(json.dumps(report, indent=2, default=str))
    return report
