"""Removing scratch trees reliably: git objects and some tools leave read-only files on Windows."""

from __future__ import annotations

import os
import shutil
import stat
import sys
from collections.abc import Callable
from pathlib import Path
from typing import Any


def _make_writable_and_retry(func: Callable[..., Any], path: str, _exc: object) -> None:
    os.chmod(path, stat.S_IWRITE)
    func(path)


def remove_tree(path: Path) -> None:
    """Delete `path` recursively, clearing read-only flags; raises OSError if it cannot."""
    if not path.exists():
        return
    if sys.version_info >= (3, 12):
        shutil.rmtree(path, onexc=_make_writable_and_retry)
    else:  # Python 3.11: same hook under its older name
        shutil.rmtree(path, onerror=_make_writable_and_retry)
