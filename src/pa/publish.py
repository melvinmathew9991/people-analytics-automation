"""All-or-nothing publication: a run's results replace the previous ones together, or not at all.

A run writes to staging folders next to the live ones. Only when every step has succeeded are the live folders
moved aside and the staging folders renamed into place. If anything fails, even half-way through the swap, the
previous results are put back. A marker file records an unfinished swap, so the next run can repair a crash.
"""

from __future__ import annotations

import json
import shutil
import time
from collections.abc import Iterator, Sequence
from contextlib import contextmanager
from pathlib import Path


def _side(live: Path, kind: str) -> Path:
    return live.with_name(f".{live.name}.{kind}")


def _retry(action: str, src: Path, dest: Path | None = None) -> None:
    """Windows refuses to move or delete a folder while another program reads from it, so try for a few seconds."""
    for attempt in range(8):
        try:
            if dest is not None:
                src.rename(dest)
            elif src.exists():
                shutil.rmtree(src)
            return
        except PermissionError:
            if attempt == 7:
                raise PermissionError(f"could not {action} {src}: close programs that have files in it open") from None
            time.sleep(0.1 * 2**attempt)


def _rename(src: Path, dest: Path) -> None:
    _retry("replace", src, dest)


def _remove(folder: Path) -> None:
    _retry("delete", folder)


def _restore(live: Sequence[Path], existed: Sequence[str]) -> None:
    for p in live:
        previous = _side(p, "previous")
        if previous.exists():
            _remove(p)
            _rename(previous, p)
        elif p.name not in existed:
            _remove(p)  # nothing was published here before


def recover(*live: Path) -> None:
    """Undo a swap that a crash interrupted, and clear folders left behind by one that finished."""
    marker = _side(live[0], "publishing")
    if marker.exists():
        _restore(live, json.loads(marker.read_text()))
        marker.unlink()
    for p in live:
        _remove(_side(p, "previous"))


def _swap(live: Sequence[Path], staging: Sequence[Path]) -> None:
    marker = _side(live[0], "publishing")
    existed = [p.name for p in live if p.exists()]
    marker.write_text(json.dumps(existed))
    try:
        for p in live:
            if p.exists():
                _rename(p, _side(p, "previous"))
        for p, s in zip(live, staging, strict=True):
            _rename(s, p)
    except BaseException:
        _restore(live, existed)
        marker.unlink()
        raise
    marker.unlink()  # from here on the new results are the published ones
    for p in live:
        _remove(_side(p, "previous"))


@contextmanager
def staged(*live: Path, keep: Sequence[str] = ()) -> Iterator[list[Path]]:
    """Give one empty staging folder per live folder; publish them all on success, none on any exception.

    ``keep`` holds name patterns of entries that belong to other commands; they are carried over unchanged.
    """
    for p in live:
        p.parent.mkdir(parents=True, exist_ok=True)
    recover(*live)
    staging = [_side(p, "staging") for p in live]
    try:
        for s in staging:
            _remove(s)
            s.mkdir()
        yield staging
        for p, s in zip(live, staging, strict=True):
            for kept in {f for pattern in keep for f in p.glob(pattern)}:
                if kept.is_dir():
                    shutil.copytree(kept, s / kept.name)
                else:
                    shutil.copy2(kept, s / kept.name)
        _swap(live, staging)
    finally:
        for s in staging:
            _remove(s)
