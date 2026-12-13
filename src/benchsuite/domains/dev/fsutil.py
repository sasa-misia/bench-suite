"""File-tree operations timed by the dev benchmarks (pure standard library, every OS)."""

from __future__ import annotations

import os
import re
import tarfile
from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True)
class TreeStats:
    files: int
    dirs: int
    bytes: int


def extract_tgz(archive: Path, dest: Path) -> int:
    """Extract a .tar.gz with the safe `data` filter; returns the number of members."""
    with tarfile.open(archive, "r:gz") as tf:
        members = tf.getmembers()
        tf.extractall(dest, members=members, filter="data")
    return len(members)


def walk_stat(root: Path) -> TreeStats:
    """Walk the whole tree and stat every file, like an IDE or build system scanning it."""
    files = dirs = size = 0
    for current, dirnames, filenames in os.walk(root):
        dirs += len(dirnames)
        for name in filenames:
            size += os.stat(os.path.join(current, name)).st_size
            files += 1
    return TreeStats(files, dirs, size)


def search_tree(root: Path, pattern: bytes) -> int:
    """Read every file and count the regex matches (a "find in files" over the tree)."""
    regex = re.compile(pattern)
    matches = 0
    for current, _dirs, filenames in os.walk(root):
        for name in filenames:
            with open(os.path.join(current, name), "rb") as handle:
                matches += sum(1 for _ in regex.finditer(handle.read()))
    return matches
