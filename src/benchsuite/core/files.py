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


def tree_size(path: Path) -> int:
    """Bytes of the files below `path`, or of `path` itself when it is a file; files that vanish
    or cannot be read count as 0."""
    if path.is_file():
        return path.stat().st_size
    total = 0
    for folder, _dirs, names in os.walk(path):
        for name in names:
            try:
                total += os.lstat(os.path.join(folder, name)).st_size
            except OSError:
                continue
    return total


def remove_tree(path: Path) -> None:
    """Delete a folder with its contents, or a file, clearing read-only flags; raises OSError if
    it cannot."""
    if not path.exists():
        return
    if path.is_file():
        path.chmod(stat.S_IWRITE)
        path.unlink()
        return
    if sys.version_info >= (3, 12):
        shutil.rmtree(path, onexc=_make_writable_and_retry)
    else:  # Python 3.11: same hook under its older name
        shutil.rmtree(path, onerror=_make_writable_and_retry)
