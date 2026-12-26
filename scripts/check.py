"""The project's checks, in one place for the commit hook, CI and local use: ``python scripts/check.py lint types``.

With no name it runs them all. It uses the project's ``.venv`` if there is one, so it works without activating it.
"""

from __future__ import annotations

import os
import subprocess
import sys
from collections.abc import Callable
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
_venv = ROOT / ".venv" / ("Scripts/python.exe" if os.name == "nt" else "bin/python")
PYTHON = str(_venv) if _venv.exists() else sys.executable
CODE = ["src", "app", "tests", "scripts"]

# Advisories with no fixed version, assessed in docs/security.md. Remove a line as soon as a fix is released.
ASSESSED = ["CVE-2026-92786", "CVE-2026-137940"]
LOCKS = ["requirements-dev.lock", "requirements-api.lock"]  # the first includes everything in requirements.lock
# generated files: hashes and figures look like keys to the scanner
NOT_SCANNED = r"\.lock$|^data[\\/]"


def _run(*args: str) -> int:
    return subprocess.run([PYTHON, "-m", *args], cwd=ROOT).returncode


def lint() -> int:
    return _run("ruff", "check", *CODE) or _run("ruff", "format", "--check", *CODE)


def types() -> int:
    return _run("mypy")


def secrets() -> int:
    """Every tracked or staged file. A reviewed false alarm carries the comment ``pragma: allowlist secret``."""
    listed = subprocess.run(["git", "ls-files"], cwd=ROOT, check=True, capture_output=True, text=True).stdout.split("\n")
    files = [f for f in listed if f and (ROOT / f).is_file()]
    return _run("detect_secrets.pre_commit_hook", "--exclude-files", NOT_SCANNED, *files)


def dependencies() -> int:
    ignore = [x for cve in ASSESSED for x in ("--ignore-vuln", cve)]
    return max(_run("pip_audit", "-r", lock, "--require-hashes", "--disable-pip", *ignore) for lock in LOCKS)


def code() -> int:
    """Each reviewed warning carries ``nosec``, its rule and the reason. Bandit also logs every one of them: left out here."""
    cmd = [PYTHON, "-m", "bandit", "-q", "-c", "pyproject.toml", "-r", "src", "app", "scripts"]
    done = subprocess.run(cmd, cwd=ROOT, capture_output=True, text=True, encoding="utf-8", errors="replace")
    print(done.stdout + "".join(x for x in done.stderr.splitlines(keepends=True) if "nosec encountered" not in x), end="")
    return done.returncode


def tests() -> int:
    return _run("pytest", "--cov=pa", "--cov-report=term-missing")


CHECKS: dict[str, Callable[[], int]] = {
    "lint": lint, "types": types, "secrets": secrets, "dependencies": dependencies, "code": code, "tests": tests,
}  # fmt: skip


def main(names: list[str]) -> int:
    unknown = set(names) - set(CHECKS)
    if unknown:
        print(f"unknown check {sorted(unknown)}; use {list(CHECKS)}")
        return 2
    failed = []
    for name in names or CHECKS:
        print(f"== {name}", flush=True)
        if CHECKS[name]():
            failed.append(name)
    print(f"FAILED: {', '.join(failed)}" if failed else "All checks passed")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
