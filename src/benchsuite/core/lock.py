"""One run at a time per machine: two benchmark runs in parallel corrupt each other's numbers."""

from __future__ import annotations

import os
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

import psutil

from benchsuite.core.i18n import T


class RunLockedError(RuntimeError):
    pass


@contextmanager
def run_lock(path: Path) -> Iterator[None]:
    """Hold `path` (a file with the owner's PID) for the duration of a run.

    A lock left by a process that no longer exists (crash, power loss) is taken over.
    """
    path.parent.mkdir(parents=True, exist_ok=True)
    for _attempt in range(2):
        try:
            fd = os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
        except FileExistsError:
            owner = path.read_text(encoding="utf-8").strip()
            if owner.isdigit() and psutil.pid_exists(int(owner)) and int(owner) != os.getpid():
                raise RunLockedError(T("lock.busy", pid=owner, path=str(path))) from None
            path.unlink(missing_ok=True)  # stale lock
            continue
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            fh.write(str(os.getpid()))
        break
    else:
        raise RunLockedError(T("lock.cannot_acquire", path=str(path)))
    try:
        yield
    finally:
        path.unlink(missing_ok=True)
