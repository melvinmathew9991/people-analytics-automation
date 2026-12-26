"""One small end-to-end pipeline run shared by the integration tests (about 30 seconds)."""

from __future__ import annotations

import os
from dataclasses import replace
from pathlib import Path

import pytest

os.environ.setdefault("PA_HMAC_KEY", "test-only-key")

from pa import config  # noqa: E402
from pa.cli import Paths, run  # noqa: E402

SMALL = replace(config.SimConfig(), n_initial=1_500, seed=7)


@pytest.fixture(scope="session")
def pipeline(tmp_path_factory: pytest.TempPathFactory) -> tuple[Paths, dict[str, object]]:
    base: Path = tmp_path_factory.mktemp("run")
    paths = Paths.under(base)
    summary = run(paths, SMALL, key=b"test-only-key", keep_raw=True)
    return paths, summary
