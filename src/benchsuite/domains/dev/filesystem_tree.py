"""dev.filesystem_tree: extract, scan, search, byte-compile and delete the CPython source tree.

The "search" stage reads every file and runs CPython's `re` on it: it measures file opening and
reading (with the antivirus scan-on-open, where one is active) plus Python regex speed. It is
not ripgrep: no SIMD literal search, no parallel walk."""

from __future__ import annotations

import sys
import time
from pathlib import Path
from typing import Any

from benchsuite.core import proc
from benchsuite.core.context import Context
from benchsuite.core.files import remove_tree
from benchsuite.core.i18n import T
from benchsuite.core.model import Better, Metric, Outcome
from benchsuite.core.timing import repeat_stages, timed
from benchsuite.domains.dev import fsutil
from benchsuite.domains.dev.tools import CPYTHON_SRC, CPYTHON_VERSION
from benchsuite.parameters.dev import COMPILEALL_EXCLUDE, SEARCH_PATTERN, TREE_RUNS

STAGES = (
    ("extract", T("dev.filesystem_tree.metric.extract")),
    ("walk_stat", T("dev.filesystem_tree.metric.walk_stat")),
    ("search", T("dev.filesystem_tree.metric.search")),
    ("compileall", T("dev.filesystem_tree.metric.compileall")),
    ("delete", T("dev.filesystem_tree.metric.delete")),
)
NOTES = {"search": T("dev.filesystem_tree.note.search")}


def compileall_args(lib_dir: Path) -> list[str]:
    """Byte-compile with the running interpreter on all cores (-j 0), isolated mode. The one behind
    the virtual environment: on Windows the environment's own only starts it, and it is the program
    at work that must stay out of power saving (core/scheduling.py)."""
    return [
        getattr(sys, "_base_executable", None) or sys.executable, "-I", "-m", "compileall", "-q", "-j", "0",
        "-x", COMPILEALL_EXCLUDE, str(lib_dir),
    ]  # fmt: skip


def _pass(ctx: Context, archive: Path, facts: dict[str, Any]) -> dict[str, float]:
    tree = ctx.work_dir / "tree"
    remove_tree(tree)
    out: dict[str, float] = {}
    start = time.perf_counter()
    facts["members"] = fsutil.extract_tgz(archive, tree)
    out["extract"] = time.perf_counter() - start
    root = tree / f"Python-{CPYTHON_VERSION}"
    start = time.perf_counter()
    stats = fsutil.walk_stat(root)
    out["walk_stat"] = time.perf_counter() - start
    facts["files"], facts["dirs"], facts["bytes"] = stats.files, stats.dirs, stats.bytes
    start = time.perf_counter()
    facts["search_matches"] = fsutil.search_tree(root, SEARCH_PATTERN)
    out["search"] = time.perf_counter() - start
    result = proc.run(
        compileall_args(root / "Lib"), cwd=ctx.work_dir, log_to=ctx.raw_dir / "compileall.log"
    )
    out["compileall"] = result.elapsed_s
    out["delete"] = timed(lambda: remove_tree(tree))
    return out


def run(ctx: Context) -> Outcome:
    archive = ctx.tools.path(CPYTHON_SRC.id)
    archive.read_bytes()  # the archive itself in the file cache: the pass times the tree
    facts: dict[str, Any] = {}
    stages = repeat_stages(ctx, lambda: _pass(ctx, archive, facts), ctx.param(TREE_RUNS), warmup=0)
    files = facts["files"]
    metrics = [
        Metric.of(
            "total",
            T("dev.filesystem_tree.metric.total"),
            "s",
            Better.LOWER,
            [sum(stages[k][i] for k, _ in STAGES) for i in range(len(stages["extract"]))],
        ),
        *(
            Metric.of(key, title, "s", Better.LOWER, stages[key], note=NOTES.get(key, ""))
            for key, title in STAGES
        ),
        Metric.of(
            "extract_rate",
            T("dev.filesystem_tree.metric.extract_rate"),
            "files/s",
            Better.HIGHER,
            [files / t for t in stages["extract"]],
        ),
    ]
    info = {
        "workload": {
            "source": f"Python-{CPYTHON_VERSION}.tgz",
            "search_pattern": SEARCH_PATTERN.decode(),
            "compileall_exclude": COMPILEALL_EXCLUDE,
        },
        **facts,
        # compileall and the search run on this interpreter: its version changes those stages
        "interpreter": sys.version.split()[0],
        "work_dir": str(ctx.work_dir),
        "note": T("dev.filesystem_tree.info.note"),
    }
    return Outcome(metrics=metrics, info=info)
