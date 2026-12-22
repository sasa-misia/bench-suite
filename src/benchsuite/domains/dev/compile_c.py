"""dev.compile_c: C compilation with zig cc (clang) — one big translation unit, then a
parallel build of many small ones."""

from __future__ import annotations

import itertools
import os
import time
from collections.abc import Sequence
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any

from benchsuite.core import proc
from benchsuite.core.context import Context
from benchsuite.core.i18n import T
from benchsuite.core.model import Better, Metric, Outcome
from benchsuite.domains.dev.tools import (
    LUA_SRC,
    LUA_VERSION,
    SQLITE_AMALGAMATION,
    SQLITE_VERSION,
    ZIG_VERSION,
    zig_executable,
)
from benchsuite.parameters.dev import (
    C_CPU_FLAG,
    C_OPT_FLAG,
    COMPILE_TIMEOUT_S,
    LUA_CFLAGS,
    LUA_RUNS,
    SQLITE_RUNS,
)

BYTES_PER_KB = 1024

# A file touching the usual libc headers: compiled once so that zig's first-run setup (cache
# folders, header lookup) is not part of any measured compile.
WARMUP_SOURCE = (
    "#include <stdio.h>\n#include <stdlib.h>\n#include <string.h>\n#include <math.h>\n"
    'int main(void) { printf("%f", sqrt((double)strlen("bench"))); return EXIT_SUCCESS; }\n'
)


def scaling(serial_s: Sequence[float], parallel_s: Sequence[float]) -> list[float]:
    """Speed-up of each parallel build over the serial build of the same pass."""
    if len(serial_s) != len(parallel_s) or not serial_s:
        raise ValueError("need paired, non-empty serial and parallel samples")
    return [s / p for s, p in zip(serial_s, parallel_s, strict=True)]


class _Compiler:
    """Runs `zig cc -c`. Every compile gets a new -DBENCHSUITE_NONCE value: zig caches C
    objects by their inputs, so without it a repeated compile is a cache hit (measured:
    4.7 s -> 0.4 s), not a compile. The define changes no code."""

    def __init__(self, zig: Path, work: Path) -> None:
        self._zig = zig
        self._env = dict(os.environ)
        self._env["ZIG_GLOBAL_CACHE_DIR"] = str(work / "zig-global-cache")
        self._env["ZIG_LOCAL_CACHE_DIR"] = str(work / "zig-local-cache")
        self._nonce = itertools.count(1)

    def version(self) -> str:
        return proc.run([self._zig, "version"], env=self._env).stdout.strip()

    def compile(
        self, source: Path, obj: Path, flags: Sequence[str] = (), log_to: Path | None = None
    ) -> float:
        args: list[str | Path] = [
            self._zig, "cc", "-c", C_OPT_FLAG, C_CPU_FLAG, f"-DBENCHSUITE_NONCE={next(self._nonce)}",
            *flags, source, "-o", obj,
        ]  # fmt: skip
        return proc.run(args, env=self._env, timeout_s=COMPILE_TIMEOUT_S, log_to=log_to).elapsed_s


def _build(cc: _Compiler, sources: Sequence[Path], out_dir: Path, jobs: int) -> float:
    """Compile every source with `jobs` compiler processes at once; wall-clock seconds."""
    out_dir.mkdir(parents=True, exist_ok=True)
    start = time.perf_counter()
    with ThreadPoolExecutor(max_workers=jobs) as pool:
        futures = [
            pool.submit(cc.compile, src, out_dir / f"{src.stem}.o", LUA_CFLAGS) for src in sources
        ]
        for future in futures:
            future.result()  # re-raises a failed compile with its compiler output
    return time.perf_counter() - start


def run(ctx: Context) -> Outcome:
    work = ctx.work_dir
    cc = _Compiler(zig_executable(ctx), work)
    version = cc.version()
    warmup_c = work / "warmup.c"
    warmup_c.write_text(WARMUP_SOURCE, encoding="utf-8")
    cc.compile(warmup_c, work / "warmup.o", log_to=ctx.raw_dir / "warmup.log")

    sqlite_c = ctx.tools.path(SQLITE_AMALGAMATION.id)
    sqlite_o = work / "sqlite3.o"
    sqlite = ctx.repeat(
        lambda: cc.compile(sqlite_c, sqlite_o, log_to=ctx.raw_dir / "sqlite3.log"),
        ctx.param(SQLITE_RUNS),
        warmup=0,  # the warm-up file already paid zig's first-run cost; one compile is ~30 s
    )

    lua_sources = sorted(ctx.tools.path(LUA_SRC.id).glob("*.c"))
    jobs = ctx.platform.logical_cpus
    _build(cc, lua_sources, work / "lua-warmup", jobs)  # sources and headers in the file cache
    runs = ctx.param(LUA_RUNS)
    serial: list[float] = []
    parallel: list[float] = []
    for i in range(runs):
        serial.append(_build(cc, lua_sources, work / f"lua-1-{i}", 1))
        parallel.append(_build(cc, lua_sources, work / f"lua-n-{i}", jobs))
    metrics = [
        Metric.of("sqlite_o2", T("dev.compile_c.metric.sqlite", flag=C_OPT_FLAG), "s",
                  Better.LOWER, sqlite),
        Metric.of("lua_1job", T("dev.compile_c.metric.lua_1job", files=len(lua_sources)), "s",
                  Better.LOWER, serial),
        Metric.of("lua_njobs", T("dev.compile_c.metric.lua_njobs", jobs=jobs), "s",
                  Better.LOWER, parallel),
        Metric.of("lua_scaling", T("dev.compile_c.metric.lua_scaling", jobs=jobs), "x",
                  Better.INFO, scaling(serial, parallel)),
    ]  # fmt: skip
    info: dict[str, Any] = {
        "workload": {
            "zig_version": ZIG_VERSION,
            "sqlite_version": SQLITE_VERSION,
            "lua_version": LUA_VERSION,
            "lua_files": len(lua_sources),
            "cpu_target": f"{ctx.platform.arch} {C_CPU_FLAG}",
            "sqlite_flags": C_OPT_FLAG,
            "lua_flags": " ".join((C_OPT_FLAG, *LUA_CFLAGS)),
        },
        "compiler": T("dev.compile_c.info.compiler", version=version),
        "sqlite_object_kb": round(sqlite_o.stat().st_size / BYTES_PER_KB),
        "jobs": jobs,
        "warmup": T("dev.compile_c.info.warmup"),
    }
    return Outcome(metrics=metrics, info=info)
