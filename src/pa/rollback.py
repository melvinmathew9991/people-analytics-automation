"""Put the results of an earlier run back. Every run keeps a copy of what it published in ``data/runs/<run id>/published/``.

The copy is checked against that run's manifest first, and goes live the same way as a new run: everything or nothing.
"""

from __future__ import annotations

import json
import shutil
from collections.abc import Sequence
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from pa import manifest, publish

LOG = "rollbacks.jsonl"


class RollbackError(RuntimeError):
    """There is no intact earlier run to go back to. Nothing was changed."""


def available(runs: Path) -> list[str]:
    """Runs whose published files were kept, oldest first."""
    return sorted(p.parent.name for p in runs.glob(f"[0-9]*T*Z/{manifest.PUBLISHED}") if (p.parent / manifest.NAME).exists())


def _checked(folder: Path) -> dict[str, Any]:
    m: dict[str, Any] = json.loads((folder / manifest.NAME).read_text())
    kept = folder / manifest.PUBLISHED
    wrong = [
        f"{group}/{name}"
        for group in ("outputs", "powerbi")
        for name, digest in m[group].items()
        if not (kept / group / name).is_file() or manifest.sha256(kept / group / name) != digest
    ]
    if wrong:
        raise RollbackError(f"the copy of run {folder.name} is damaged, nothing was changed: {', '.join(wrong)}")
    return m


def rollback(
    outputs: Path, powerbi: Path, runs: Path, keep: Sequence[str], to: str | None = None, reason: str = ""
) -> dict[str, Any]:
    """Publish run ``to`` again, or the latest one before the live run. ``keep`` names files of other commands, left as they are."""
    publish.recover(outputs, powerbi)
    manifest.settle(runs, outputs, powerbi)
    found = outputs / manifest.NAME
    live = json.loads(found.read_text())["run_id"] if found.exists() else None
    kept = available(runs)
    target = to or max((r for r in kept if live is None or r < live), default=None)
    if target not in kept:
        what = f"no saved results for run {to}" if to else f"no saved results from before run {live}"
        raise RollbackError(f"{what}; saved: {', '.join(kept) or 'none'}")
    folder = runs / str(target)
    m = _checked(folder)
    with publish.staged(outputs, powerbi, keep=keep) as staging:
        for group, new in zip(("outputs", "powerbi"), staging, strict=True):
            for name in m[group]:  # only what the manifest lists
                (new / name).parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(folder / manifest.PUBLISHED / group / name, new / name)
        shutil.copy2(folder / manifest.NAME, staging[0] / manifest.NAME)
    line = {"time": datetime.now(UTC).isoformat(timespec="seconds"), "from": live, "to": target, "reason": reason}
    with (runs / LOG).open("a", encoding="utf-8") as f:
        f.write(json.dumps(line) + "\n")
    return line
