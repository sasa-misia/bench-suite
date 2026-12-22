"""cpu.7zip: the official 7-Zip benchmark (`7z b`), LZMA compression/decompression ratings in
MIPS on one thread and on all threads: the industry-standard integer/branch/memory CPU score."""

from __future__ import annotations

from pathlib import Path

from benchsuite.core import proc
from benchsuite.core.context import Context
from benchsuite.core.i18n import T, Text
from benchsuite.core.model import Asset, Better, Metric, Outcome, ToolSpec
from benchsuite.domains.cpu.sevenzip_parse import BenchOutput, parse
from benchsuite.parameters.cpu import (
    SEVENZIP_DICT_LOG2,
    SEVENZIP_PASSES,
    SEVENZIP_TIMEOUT_S,
    SEVENZIP_UNIX_SIZE_MB,
    SEVENZIP_WINDOWS_SIZE_MB,
)

TOOL_ID = "7zip"

# 7zr.exe (standalone, LZMA-only console 7-Zip) from the official 7-Zip 26.06 GitHub release
# (github.com/ip7z/7zip, linked from www.7-zip.org); SHA-256 is the release asset `digest`.
# Linux/macOS: the official 7zz console builds (.tar.xz) of the same release, same digests.
# 7zr.exe on Windows is a 32-bit x86 build and 7zz a native 64-bit one: compare MIPS only
# between runs of the same build (recorded in info).
TOOL = ToolSpec(
    id=TOOL_ID,
    version="26.06",
    homepage="https://www.7-zip.org",
    license="LGPL-2.1 (7zr: public domain LZMA + LGPL)",
    assets={
        "windows-x86_64": Asset(
            url="https://github.com/ip7z/7zip/releases/download/26.06/7zr.exe",
            sha256="e80db2dad715a6c5adabe292d31ed54e11f4e9b99ca349827b50573b175891bc",
            size_mb=SEVENZIP_WINDOWS_SIZE_MB,
            kind="file",
            entry="7zr.exe",
        ),
        "linux-x86_64": Asset(
            url="https://github.com/ip7z/7zip/releases/download/26.06/7z2606-linux-x64.tar.xz",
            sha256="2b539cf067b2ad48e1baa5093dbaa8818b73542d1222a0ffde9dc5f2922ea62e",
            size_mb=SEVENZIP_UNIX_SIZE_MB,
            kind="tar.xz",
            entry="7zz",
        ),
        "linux-arm64": Asset(
            url="https://github.com/ip7z/7zip/releases/download/26.06/7z2606-linux-arm64.tar.xz",
            sha256="edcc408aacce77da5223728f2eceb5e9f6dc713b8a9df934ad21e2a7f7560627",
            size_mb=SEVENZIP_UNIX_SIZE_MB,
            kind="tar.xz",
            entry="7zz",
        ),
        "darwin-arm64": Asset(
            url="https://github.com/ip7z/7zip/releases/download/26.06/7z2606-mac.tar.xz",
            sha256="b6f17920b4240940461dac8ef4009891881ac44d2a5ead625ede2ec8472185dd",
            size_mb=SEVENZIP_UNIX_SIZE_MB,
            kind="tar.xz",
            entry="7zz",
        ),
        "darwin-x86_64": Asset(
            url="https://github.com/ip7z/7zip/releases/download/26.06/7z2606-mac-x64.tar.xz",
            sha256="3af68b124052da7fc2a246c96b0bea6a68bfee389baa788f4cead1a133445586",
            size_mb=SEVENZIP_UNIX_SIZE_MB,
            kind="tar.xz",
            entry="7zz",
        ),
    },
)


def command(exe: Path, passes: int, dict_log2: int, threads: int) -> list[str]:
    return [str(exe), "b", str(passes), f"-mmt{threads}", f"-md{dict_log2}"]


MODE_SINGLE = T("cpu.7zip.mode.single")
MODE_MULTI = T("cpu.7zip.mode.multi")


def metrics_for(out: BenchOutput, suffix: str, mode: Text) -> list[Metric]:
    """One sample per pass, from the rows of the requested (largest) dictionary only: above
    -md22 7-Zip prints a row per dictionary size in each pass, and mixing them would show the
    difference between sizes as measurement noise."""
    largest = max(p.dict_log2 for p in out.passes)
    passes = [p for p in out.passes if p.dict_log2 == largest]
    note = T("cpu.7zip.note.threads_dict", threads=out.threads, dict_log2=largest)
    return [
        Metric.of(
            f"compress_{suffix}",
            T("cpu.7zip.metric.compress", mode=mode),
            "MIPS",
            Better.HIGHER,
            [p.compress.rating_mips for p in passes],
            note=note,
        ),
        Metric.of(
            f"decompress_{suffix}",
            T("cpu.7zip.metric.decompress", mode=mode),
            "MIPS",
            Better.HIGHER,
            [p.decompress.rating_mips for p in passes],
            note=note,
        ),
        Metric.of(
            f"total_{suffix}",
            T("cpu.7zip.metric.total", mode=mode),
            "MIPS",
            Better.HIGHER,
            [p.total_mips for p in passes],
            note=note,
        ),
    ]


def _bench(ctx: Context, exe: Path, threads: int, name: str) -> BenchOutput:
    passes = ctx.param(SEVENZIP_PASSES)
    args = command(exe, passes, ctx.param(SEVENZIP_DICT_LOG2), threads)
    ctx.progress(T("cpu.7zip.progress.passes", passes=passes, threads=threads))
    result = proc.run(args, timeout_s=SEVENZIP_TIMEOUT_S, log_to=ctx.raw_dir / f"7zip_{name}.txt")
    return parse(result.stdout)


def run(ctx: Context) -> Outcome:
    exe = ctx.tools.path(TOOL_ID)
    threads = ctx.platform.logical_cpus
    single = _bench(ctx, exe, 1, "1t")
    multi = _bench(ctx, exe, threads, "nt")
    metrics = metrics_for(single, "1t", MODE_SINGLE) + metrics_for(multi, "nt", MODE_MULTI)
    totals = {m.key: m.value for m in metrics}
    speedup = totals["total_nt"] / totals["total_1t"]
    # One dictionary, one row per pass (quick): nothing to choose, the same as before 0.3.0.
    ladder = len({p.dict_log2 for p in multi.passes}) > 1
    metrics.append(
        Metric.of("speedup_nt", T("cpu.7zip.metric.speedup_nt"), "x", Better.INFO, speedup)
    )
    return Outcome(
        metrics=metrics,
        info={
            # 7zr.exe (Windows) is a 32-bit x86 build, 7zz (Linux/macOS) a 64-bit one: their
            # MIPS differ for the same CPU, so the build is part of the workload.
            "workload": {
                "version": single.version,
                "build": single.arch,
                "passes": ctx.param(SEVENZIP_PASSES),
                "dict_log2": ctx.param(SEVENZIP_DICT_LOG2),
                **({"rows": "largest dictionary"} if ladder else {}),
            },
            "threads_nt": multi.threads,
            "usage_nt_pct": multi.tot_usage_pct,
            "ru_mips_1t": single.tot_ru_mips,
            "ru_mips_nt": multi.tot_ru_mips,
            "freq_1t_mhz": list(single.freq_1t_mhz),
            "ram_usage_nt_mb": multi.ram_usage_mb,
            "build_note": T("cpu.7zip.info.build_note"),
        },
    )
