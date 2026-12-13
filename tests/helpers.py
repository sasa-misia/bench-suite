"""Test helpers: a real Context pointing at a temporary .bench folder."""

from __future__ import annotations

import logging
from pathlib import Path

from benchsuite.core import platform, registry
from benchsuite.core.context import Context, Options
from benchsuite.core.fetch import ToolStore
from benchsuite.core.model import Level
from benchsuite.core.paths import BenchPaths


def make_context(
    tmp_path: Path,
    level: Level = Level.QUICK,
    options: Options | None = None,
    bench_root: Path | None = None,
) -> Context:
    """`bench_root` lets hardware tests reuse the real .bench (already downloaded tools)."""
    paths = BenchPaths(bench_root or tmp_path / ".bench")
    info = platform.current()
    work = tmp_path / "work"
    work.mkdir(parents=True, exist_ok=True)
    return Context(
        level=level,
        options=options or Options(),
        platform=info,
        paths=paths,
        tools=ToolStore(paths, registry.load().tools, info.key),
        work_dir=work,
        raw_dir=tmp_path / "raw",
        log=logging.getLogger("test"),
        progress=lambda _m: None,
    )
