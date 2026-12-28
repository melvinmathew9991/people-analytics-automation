"""One run at a time in a data folder. The operating system holds the lock, so it is gone when a program ends, even after a crash."""

from __future__ import annotations

import os
import sys
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

NAME = "run.lock"


class BusyError(RuntimeError):
    """Another run is using the same data folder."""


def _take(fd: int) -> None:
    if sys.platform == "win32":
        import msvcrt

        msvcrt.locking(fd, msvcrt.LK_NBLCK, 1)
    else:
        import fcntl

        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)


@contextmanager
def only_one(folder: Path) -> Iterator[None]:
    """Hold the lock file in ``folder``, or stop at once if another run has it."""
    folder.mkdir(parents=True, exist_ok=True)
    fd = os.open(folder / NAME, os.O_RDWR | os.O_CREAT)
    try:
        try:
            _take(fd)
        except OSError as exc:
            raise BusyError(f"another run is using {folder.parent}; wait until it has finished") from exc
        yield
    finally:
        os.close(fd)  # also releases the lock
