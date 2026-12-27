"""Run manifest: which data, code, settings and model produced the published figures.

Each run that publishes gets a folder ``data/runs/<run id>/`` with its manifest, saved model and a copy of what it published. The manifest is also
published with the results. It holds hashes and settings, never a row about a person and never the secret key.
"""

from __future__ import annotations

import hashlib
import json
import platform
import shutil
import subprocess
from collections.abc import Iterable
from dataclasses import asdict
from datetime import UTC, datetime
from importlib import metadata
from pathlib import Path
from typing import Any

import joblib

from pa.config import ROOT, SETTINGS, SimConfig

NAME = "manifest.json"
MODEL = "attrition_model.joblib"
PUBLISHED = "published"  # copy of the published files in the run folder, for ``pa rollback``
CODE = ("src", "sql", "config", "requirements.lock")  # what decides the results
PACKAGES = ("duckdb", "lifelines", "lightgbm", "numpy", "pandas", "pyarrow", "scikit-learn", "scipy", "shap", "statsmodels")


class ManifestError(RuntimeError):
    """A file is missing or is not the one the manifest describes."""


def sha256(path: Path) -> str:
    """Hash of a file. Text is hashed with Unix line endings, because git may change them on checkout."""
    data = path.read_bytes()
    if path.suffix in {".json", ".csv", ".html"}:
        data = data.replace(b"\r\n", b"\n")
    return hashlib.sha256(data).hexdigest()


def hashes(folder: Path, names: Iterable[str] | None = None) -> dict[str, str]:
    """Hash per file, by its path inside ``folder``."""
    files = [folder / n for n in names] if names is not None else [p for p in folder.rglob("*") if p.is_file()]
    return {p.relative_to(folder).as_posix(): sha256(p) for p in sorted(files)}


def _git(*args: str) -> str | None:
    try:
        return subprocess.run(["git", *args], cwd=ROOT, capture_output=True, text=True, check=True).stdout.strip()
    except (OSError, subprocess.CalledProcessError):
        return None  # not a checkout, or git is not installed


def code_version() -> dict[str, Any]:
    changes = _git("status", "--porcelain", "--", *CODE)
    return {"commit": _git("rev-parse", "HEAD"), "uncommitted_changes": None if changes is None else bool(changes)}


def run_id(started: datetime) -> str:
    return started.strftime("%Y%m%dT%H%M%SZ")


def describe(sim: SimConfig | None, inputs: dict[str, str], now: datetime | None = None) -> dict[str, Any]:
    """The part of the manifest known before any result: when, which code, which settings, which data."""
    started = now or datetime.now(UTC)
    return {
        "run_id": run_id(started),
        "started": started.isoformat(timespec="seconds"),
        "code": code_version(),
        "simulation": asdict(sim) if sim else None,  # None: the exports were supplied, not simulated
        "settings": SETTINGS,
        "environment": {
            "python": platform.python_version(),
            "system": platform.system(),
            "packages": {p: metadata.version(p) for p in PACKAGES},
        },
        "inputs": inputs,
    }


def save_model(model: Any, trained_on: dict[str, Any], folder: Path) -> dict[str, Any]:
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / MODEL
    joblib.dump(model, path)
    return {"file": path.name, "sha256": sha256(path), **trained_on}


def load_model(run: Path) -> Any:
    """The saved model of a run. A model file can run code when it is opened, so its hash is checked first."""
    found = json.loads((run / NAME).read_text())["model"]
    if found is None:
        raise ManifestError(f"{run.name} saved no model")
    path = run / found["file"]
    if not path.exists() or sha256(path) != found["sha256"]:
        raise ManifestError(f"{path} is missing or has been changed; not opened")
    return joblib.load(path)


def pending(runs: Path, run_id: str) -> Path:
    """Where a run keeps its model until its results are published."""
    return runs / f".{run_id}"


def settle(runs: Path, outputs: Path, powerbi: Path) -> None:
    """Keep the folder of the run that is published now, with a copy of its files; drop those of runs that never got that far."""
    manifest = outputs / NAME
    about = json.loads(manifest.read_text()) if manifest.exists() else {}
    live = about.get("run_id")
    for folder in runs.glob(".*T*Z"):
        if folder.name == f".{live}":
            for source, group in ((outputs, "outputs"), (powerbi, "powerbi")):
                for name in about.get(group, {}):
                    copy = folder / PUBLISHED / group / name
                    copy.parent.mkdir(parents=True, exist_ok=True)
                    shutil.copy2(source / name, copy)
            shutil.copy2(manifest, folder / NAME)
            folder.rename(runs / str(live))
        else:
            shutil.rmtree(folder)


def verify(outputs: Path, powerbi: Path, runs: Path) -> dict[str, Any]:
    """Compare the published files with the manifest, and say where they came from."""
    path = outputs / NAME
    if not path.exists():
        raise ManifestError(f"no manifest in {outputs}")
    m = json.loads(path.read_text())
    changed = []
    for folder, group in ((outputs, "outputs"), (powerbi, "powerbi")):
        changed += [f"{group}/{f}" for f, h in m[group].items() if not (folder / f).exists() or sha256(folder / f) != h]
    model = runs / m["run_id"] / MODEL
    state = "none saved" if m["model"] is None else "not on this computer"
    if m["model"] and model.exists():
        state = "matches" if sha256(model) == m["model"]["sha256"] else "changed"
        changed += [str(model)] if state == "changed" else []
    return {
        "run_id": m["run_id"],
        "code": m["code"],
        "simulation": m["simulation"],
        "inputs": m["inputs"],
        "model": state,
        "files_checked": len(m["outputs"]) + len(m["powerbi"]),
        "changed": changed,
    }
