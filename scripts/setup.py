"""Set up the project from a fresh checkout, on Windows or Linux: ``python scripts/setup.py``.

Needs git, an internet connection and any Python from 3.9. It finds Python 3.13 or downloads it for this project only,
installs the exact locked packages into ``.venv``, creates ``.env`` with new random keys, turns on the commit checks and
runs the tests. Nothing outside this folder is changed, except that a downloaded Python is kept in uv's own folder.
"""

from __future__ import annotations

import argparse
import os
import secrets
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
VENV = ROOT / ".venv"
WANTED = "3.13"
UV = "uv==0.14.0"  # only used to download Python


def python_in(venv: Path) -> Path:
    return venv / ("Scripts/python.exe" if os.name == "nt" else "bin/python")


def run(*cmd: object, **kwargs: object) -> None:
    print("  $", " ".join(str(c) for c in cmd), flush=True)
    subprocess.run([str(c) for c in cmd], check=True, cwd=ROOT, **kwargs)  # type: ignore[call-overload]


def version_of(*cmd: str) -> str | None:
    try:
        done = subprocess.run(
            [*cmd, "-c", "import sys; print('%d.%d' % sys.version_info[:2])"], capture_output=True, text=True, timeout=60
        )
    except (OSError, subprocess.TimeoutExpired):
        return None
    return done.stdout.strip() if done.returncode == 0 else None


def find_python() -> list[str]:
    for cmd in ([sys.executable], ["py", f"-{WANTED}"], [f"python{WANTED}"], ["python3"], ["python"]):
        if version_of(*cmd) == WANTED:
            return cmd
    print(f"Python {WANTED} not found: downloading it with uv")
    with tempfile.TemporaryDirectory(prefix="pa_setup_") as tmp:
        run(sys.executable, "-m", "venv", tmp)
        tool = python_in(Path(tmp))
        run(tool, "-m", "pip", "install", "--quiet", "--disable-pip-version-check", UV)
        run(tool, "-m", "uv", "python", "install", WANTED)
        found = subprocess.run(
            [str(tool), "-m", "uv", "python", "find", "--no-project", "--managed-python", WANTED],
            check=True, capture_output=True, text=True,
        )  # fmt: skip
    return [found.stdout.strip()]


def make_venv(recreate: bool) -> None:
    python = python_in(VENV)
    if VENV.exists():
        has = version_of(str(python))
        if has == WANTED:
            print(f"Using the existing .venv (Python {has})")
            return
        if not recreate:
            raise SystemExit(f".venv exists with Python {has or 'unknown'}, not {WANTED}. Add --recreate to replace it.")
        shutil.rmtree(VENV)
    run(*find_python(), "-m", "venv", VENV)


def link_source() -> None:
    """Let ``python -m pa`` find the code without setting PYTHONPATH."""
    code = "import sysconfig; print(sysconfig.get_paths()['purelib'])"
    site = subprocess.run([str(python_in(VENV)), "-c", code], check=True, capture_output=True, text=True).stdout.strip()
    (Path(site) / "people_analytics.pth").write_text(f"{ROOT / 'src'}\n", encoding="utf-8")


def make_env_file() -> None:
    target = ROOT / ".env"
    if target.exists():
        print("Keeping the existing .env")
        return
    lines = []
    for line in (ROOT / ".env.example").read_text(encoding="utf-8").splitlines():
        name = line.split("=", 1)[0]
        lines.append(f"{name}={secrets.token_urlsafe(32)}" if name in ("PA_HMAC_KEY", "PA_API_KEY") else line)
    target.write_text("\n".join(lines) + "\n", encoding="utf-8")
    target.chmod(0o600)
    print("Created .env with new random keys")


def turn_on_commit_checks() -> None:
    if shutil.which("git") and (ROOT / ".git").exists():
        run("git", "config", "core.hooksPath", ".githooks")


def main() -> None:
    parser = argparse.ArgumentParser(description="Set up the project and run its tests")
    parser.add_argument("--recreate", action="store_true", help="replace a .venv made with another Python version")
    parser.add_argument("--skip-tests", action="store_true")
    args = parser.parse_args()
    make_venv(args.recreate)
    python = python_in(VENV)
    run(
        python,
        "-m",
        "pip",
        "install",
        "--quiet",
        "--disable-pip-version-check",
        "--require-hashes",
        "-r",
        "requirements-dev.lock",
    )
    link_source()
    make_env_file()
    turn_on_commit_checks()
    if not args.skip_tests:
        run(python, "-m", "pytest")
    activate = r".venv\Scripts\activate" if os.name == "nt" else "source .venv/bin/activate"
    print(f"\nReady. Next: {activate}, then python -m pa run")


if __name__ == "__main__":
    try:
        main()
    except subprocess.CalledProcessError as exc:
        raise SystemExit(f"Setup stopped: a command failed with exit code {exc.returncode} (see above)") from None
