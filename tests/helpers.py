"""Test helpers: a real Context pointing at a temporary .bench folder."""

from __future__ import annotations

import dataclasses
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
    *,
    os_name: str | None = None,
    is_admin: bool | None = None,
) -> Context:
    """`bench_root` lets hardware tests reuse the real .bench (already downloaded tools).
    `os_name` and `is_admin` let tests exercise another platform's branch on any host, with
    the tool store keyed to the overridden platform too."""
    paths = BenchPaths(bench_root or tmp_path / ".bench")
    info = platform.current()
    if os_name is not None or is_admin is not None:
        info = dataclasses.replace(
            info,
            os=os_name if os_name is not None else info.os,
            is_admin=is_admin if is_admin is not None else info.is_admin,
        )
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
