"""Setup, checks and packaging: the parts a new engineer and CI rely on."""

from __future__ import annotations

import re
import shutil
import subprocess
import sys
from pathlib import Path

import check
import pandas as pd
import pytest
import setup

from pa import mcg, warehouse
from pa.config import ROOT
from pa.opm import analyse, source


def _pins(name: str) -> dict[str, str]:
    return dict(re.findall(r"^([A-Za-z0-9._-]+)==([^\s;]+)", (ROOT / name).read_text(encoding="utf-8"), re.M))


# ---------------------------------------------------------------- packages and workflows
@pytest.mark.parametrize("lock", ["requirements-api.lock", "requirements-dev.lock"])
def test_locks_agree_with_the_runtime_lock(lock) -> None:
    main, other = _pins("requirements.lock"), _pins(lock)
    assert other and {p: v for p, v in other.items() if p in main and main[p] != v} == {}
    if lock == "requirements-dev.lock":
        assert set(main) <= set(other)


def test_api_starts_without_the_modelling_libraries() -> None:
    code = "import sys, pa.api; print(sorted({'duckdb', 'lightgbm', 'sklearn', 'shap', 'streamlit', 'statsmodels'} & set(sys.modules)))"
    done = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, cwd=ROOT / "src", check=True)
    assert done.stdout.strip() == "[]"


def test_workflow_actions_are_pinned_to_commits() -> None:
    uses = [u for f in (ROOT / ".github" / "workflows").glob("*.yml") for u in re.findall(r"uses: (\S+)", f.read_text())]
    assert uses and [u for u in uses if not re.fullmatch(r"actions/[\w-]+@[0-9a-f]{40}", u)] == []


# ---------------------------------------------------------------- checks
def _scan(path: Path) -> int:
    pytest.importorskip("detect_secrets")
    return subprocess.run([sys.executable, "-m", "detect_secrets.pre_commit_hook", path.name], cwd=path.parent).returncode


def test_a_planted_key_is_caught(tmp_path) -> None:
    clean, leak = tmp_path / "clean.py", tmp_path / "leak.py"
    clean.write_text('name = "People"\n')
    leak.write_text('aws = "' + "AKIA" + "QYLPMN5HFIQR7XYA" + '"\n')  # made up, and split so this file passes the scan itself
    assert _scan(clean) == 0 and _scan(leak) != 0


def test_check_reports_failures(monkeypatch, capsys) -> None:
    monkeypatch.setattr(check, "CHECKS", {"lint": lambda: 0, "types": lambda: 1})
    assert check.main(["lint"]) == 0 and check.main([]) == 1 and "FAILED: types" in capsys.readouterr().out
    assert check.main(["nonsense"]) == 2


def test_assessed_advisories_are_documented() -> None:
    text = (ROOT / "docs" / "security.md").read_text(encoding="utf-8")
    assert all(cve in text for cve in check.ASSESSED)


# ---------------------------------------------------------------- setup
def test_setup_creates_an_env_file_with_its_own_keys(monkeypatch, tmp_path) -> None:
    shutil.copy2(ROOT / ".env.example", tmp_path)
    monkeypatch.setattr(setup, "ROOT", tmp_path)
    setup.make_env_file()
    first = (tmp_path / ".env").read_text()
    keys = dict(re.findall(r"^(PA_\w+)=(.+)$", first, re.M))
    assert set(keys) == {"PA_HMAC_KEY", "PA_API_KEY"} and len(set(keys.values())) == 2
    assert all(len(v) >= 40 for v in keys.values()) and "change-me" not in first
    setup.make_env_file()
    assert (tmp_path / ".env").read_text() == first  # an existing key is never replaced


def test_setup_does_not_replace_another_environment_unasked(monkeypatch, tmp_path) -> None:
    (tmp_path / "keep.txt").write_text("x")
    monkeypatch.setattr(setup, "VENV", tmp_path)
    monkeypatch.setattr(setup, "version_of", lambda *cmd: "3.11")
    with pytest.raises(SystemExit, match="--recreate"):
        setup.make_venv(recreate=False)
    assert (tmp_path / "keep.txt").exists()


# ---------------------------------------------------------------- values that reach SQL or the network
def test_a_folder_with_an_apostrophe_works(tmp_path) -> None:
    clean, sql = tmp_path / "O'Brien", tmp_path / "sql"
    clean.mkdir()
    sql.mkdir()
    pd.DataFrame({"a": [1, 2]}).to_parquet(clean / "t.parquet")
    (sql / "01.sql").write_text("CREATE TABLE t AS SELECT * FROM read_parquet('{clean}/t.parquet')")
    assert warehouse.build(clean, tmp_path / "x.duckdb", sql) == {"t": 2}


@pytest.mark.parametrize("month", ["2021-13", "2021-1", "2021-10'; DROP TABLE x; --", ""])
def test_only_a_month_reaches_the_federal_queries(tmp_path, month) -> None:
    for window in ({"start": month}, {"end": month}):
        with pytest.raises(source.SourceError, match="YYYY-MM"):
            analyse.run(**window, download=False, base=tmp_path, db=tmp_path / "x.duckdb", out=tmp_path / "out")


def test_downloads_are_https_only() -> None:
    for get, error in ((mcg._get, mcg.MCGError), (source._get, source.SourceError)):
        for url in ("http://example.com/x", "file:///etc/passwd"):
            with pytest.raises(error, match="https"):
                get(url)
