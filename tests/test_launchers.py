"""The Unix launcher must be runnable right after a clone made from a Windows checkout."""

from __future__ import annotations

import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]


def test_bench_sh_has_unix_line_endings() -> None:
    assert b"\r" not in (ROOT / "bench.sh").read_bytes()


@pytest.mark.skipif(
    shutil.which("git") is None or not (ROOT / ".git").exists(), reason="needs a git checkout"
)
def test_bench_sh_is_executable_in_git() -> None:
    """Windows has no executable bit, so git must store it (git update-index --chmod=+x)."""
    entry = subprocess.run(
        ["git", "ls-files", "-s", "bench.sh"], cwd=ROOT, capture_output=True, text=True, check=True
    ).stdout
    assert entry.startswith("100755"), entry
