"""dev.git: everyday git operations on the CPython source tree (4800 files)."""

from __future__ import annotations

import os
import shutil
from pathlib import Path
from typing import Any

from benchsuite.core import proc
from benchsuite.core.context import Context
from benchsuite.core.files import remove_tree
from benchsuite.core.i18n import T
from benchsuite.core.model import BenchSkipped, Better, Metric, Outcome
from benchsuite.core.timing import repeat_stages
from benchsuite.domains.dev import fsutil
from benchsuite.domains.dev.tools import CPYTHON_SRC, CPYTHON_VERSION
from benchsuite.parameters.dev import GIT_GC, GIT_MODIFIED_FILES, GIT_RUNS, GIT_TIMEOUT_S

BRANCH_MAIN = "main"
BRANCH_FEATURE = "bench-feature"
EDIT_LINE = b"\n# bench-suite edit\n"

# Settings passed with -c on every command: never written to any config file. The user's global
# config is replaced by an empty one (GIT_CONFIG_GLOBAL) so personal hooks, signing or aliases do
# not change the numbers; the installation's system config (e.g. Git for Windows' fscache)
# stays, because it is what this machine's git really does.
GIT_FLAGS = (
    "-c", "user.name=bench-suite", "-c", "user.email=bench-suite@example.invalid",
    "-c", "commit.gpgsign=false", "-c", "core.autocrlf=false", "-c", "gc.auto=0",
    "-c", f"init.defaultBranch={BRANCH_MAIN}", "-c", "advice.detachedHead=false",
)  # fmt: skip

STAGES = (
    ("add", T("dev.git.metric.add")),
    ("commit", T("dev.git.metric.commit")),
    ("status", T("dev.git.metric.status")),
    ("status_modified", T("dev.git.metric.status_modified")),
    ("commit_modified", T("dev.git.metric.commit_modified")),
    ("checkout", T("dev.git.metric.checkout")),
    ("gc", T("dev.git.metric.gc")),
)


def git_env() -> dict[str, str]:
    env = dict(os.environ)
    env.update({"GIT_CONFIG_GLOBAL": os.devnull, "GIT_TERMINAL_PROMPT": "0"})
    return env


def files_to_edit(root: Path, count: int) -> list[Path]:
    """The first `count` .py files of Lib in sorted order: the same files on every machine."""
    files = sorted((root / "Lib").rglob("*.py"))
    if len(files) < count:
        raise ValueError(f"only {len(files)} .py files, {count} requested")
    return files[:count]


class _Git:
    def __init__(self, exe: str, root: Path, raw_dir: Path) -> None:
        self._exe, self._root, self._raw = exe, root, raw_dir
        self._env = git_env()

    def __call__(self, *args: str) -> proc.ProcResult:
        return proc.run(
            [self._exe, *GIT_FLAGS, *args], cwd=self._root, env=self._env,
            timeout_s=GIT_TIMEOUT_S, log_to=self._raw / f"git-{args[0]}.log",
        )  # fmt: skip


def _pass(git: _Git, root: Path, edits: list[Path], do_gc: bool) -> dict[str, float]:
    remove_tree(root / ".git")
    out = {"add": git("init", "-q").elapsed_s + git("add", "-A").elapsed_s}
    out["commit"] = git("commit", "-q", "-m", "import").elapsed_s
    clean = git("status", "--porcelain")
    if clean.stdout.strip():
        raise RuntimeError(f"tree not clean after the commit: {clean.stdout[:300]!r}")
    out["status"] = clean.elapsed_s
    for path in edits:
        with path.open("ab") as handle:
            handle.write(EDIT_LINE)
    dirty = git("status", "--porcelain")
    if len(dirty.stdout.splitlines()) != len(edits):
        raise RuntimeError(
            f"git status: expected {len(edits)} modified files, got {len(dirty.stdout.splitlines())}"
        )
    out["status_modified"] = dirty.elapsed_s
    git("switch", "-q", "-c", BRANCH_FEATURE)
    out["commit_modified"] = git("commit", "-q", "-a", "-m", "edits").elapsed_s
    out["checkout"] = git("switch", "-q", BRANCH_MAIN).elapsed_s
    if do_gc:
        out["gc"] = git("gc", "-q").elapsed_s
    return out


def run(ctx: Context) -> Outcome:
    exe = shutil.which("git")
    if exe is None:
        raise BenchSkipped(T("dev.git.skip.no_git"))
    tree = ctx.work_dir / "tree"
    count, do_gc = ctx.param(GIT_MODIFIED_FILES), ctx.param(GIT_GC)
    try:
        fsutil.extract_tgz(ctx.tools.path(CPYTHON_SRC.id), tree)
        root = tree / f"Python-{CPYTHON_VERSION}"
        git = _Git(exe, root, ctx.raw_dir)
        version = git("--version").stdout.strip()
        edits = files_to_edit(root, count)
        files = fsutil.walk_stat(root).files
        stages = repeat_stages(
            ctx, lambda: _pass(git, root, edits, do_gc), ctx.param(GIT_RUNS), warmup=0
        )
    finally:
        remove_tree(tree)  # read-only git objects: the runner's cleanup would skip them
    metrics = [Metric.of(k, t, "s", Better.LOWER, stages[k]) for k, t in STAGES if k in stages]
    info: dict[str, Any] = {
        "workload": {
            "source": f"Python-{CPYTHON_VERSION}.tgz",
            "files_modified": count,
            "gc": do_gc,
        },
        "git_version": version,
        "files_in_tree": files,
        "config": T("dev.git.info.config"),
        "note": T("dev.git.info.note"),
    }
    return Outcome(metrics=metrics, info=info)
