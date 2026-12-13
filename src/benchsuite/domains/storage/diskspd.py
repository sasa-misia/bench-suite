"""storage.diskspd: CrystalDiskMark-equivalent profiles measured with Microsoft DiskSpd."""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from benchsuite.core import proc
from benchsuite.core.context import Context
from benchsuite.core.i18n import T
from benchsuite.core.model import Better, Finding, Metric, Outcome, Severity
from benchsuite.domains.storage import targets
from benchsuite.domains.storage.diskspd_xml import DiskSpdResult, parse
from benchsuite.parameters.storage import (
    DISKSPD_DURATION_S,
    DISKSPD_FILE_MIB,
    DISKSPD_PROFILES,
    DISKSPD_RANDOM_BUFFER_MIB,
    DISKSPD_RUNS,
    DISKSPD_TIMEOUT_SLACK_S,
    DISKSPD_WARMUP_S,
    LATENCY_PERCENTILES,
    MIB,
    NVME_SEQ_READ_WARN_MB_S,
    PREPARE_BLOCK_BYTES,
)

TOOL_ID = "diskspd"
AREA = "storage"
MS_TO_US = 1000.0
MODES = ("read", "write")
LATENCY_PROFILE = "rnd4k_q1t1"
MODE_TEXT = {"read": T("storage.diskspd.mode.read"), "write": T("storage.diskspd.mode.write")}


@dataclass(frozen=True)
class Profile:
    key: str
    block: int
    queue: int
    threads: int
    random: bool

    @property
    def label(self) -> str:
        """The CrystalDiskMark name of the profile, e.g. "SEQ1M Q8T1" (an id, not a sentence)."""
        return self.key.upper().replace("_", " ")


PROFILES = tuple(Profile(*p) for p in DISKSPD_PROFILES)


def command(
    exe: Path, file: Path, profile: Profile, mode: str, duration: int, warmup: int
) -> list[str]:
    """DiskSpd arguments for one profile: no OS cache and write-through (-Sh), latency (-L),
    random incompressible write content (-Z<size>), XML output."""
    args = [
        str(exe),
        f"-b{profile.block}",
        f"-d{duration}",
        f"-W{warmup}",
        f"-o{profile.queue}",
        f"-t{profile.threads}",
        "-Sh",
        "-L",
        "-Rxml",
    ]
    if profile.random:
        args.append("-r")
    if mode == "write":
        args += ["-w100", f"-Z{DISKSPD_RANDOM_BUFFER_MIB}M"]
    else:
        args.append("-w0")
    args.append(str(file))
    return args


def prepare_file(path: Path, size_bytes: int) -> None:
    """Fill the test file with random data so reads hit real NAND (never-written LBAs are
    answered by the controller without reading flash, inflating read speeds)."""
    pool = os.urandom(PREPARE_BLOCK_BYTES * 2)
    written = 0
    with path.open("wb", buffering=0) as handle:
        while written < size_bytes:
            offset = (written // PREPARE_BLOCK_BYTES) % 2 * PREPARE_BLOCK_BYTES
            n = min(PREPARE_BLOCK_BYTES, size_bytes - written)
            handle.write(pool[offset : offset + n])
            written += n
        os.fsync(handle.fileno())


def _metrics(prefix: str, profile: Profile, mode: str, runs: list[DiskSpdResult]) -> list[Metric]:
    base = f"{prefix}{profile.key}_{mode}"
    names = {"profile": profile.label, "mode": MODE_TEXT[mode]}
    out = [
        Metric.of(
            base,
            T("storage.diskspd.metric.throughput", **names),
            "MB/s",
            Better.HIGHER,
            [r.mb_s for r in runs],
        )
    ]
    if not profile.random:
        return out
    out.append(
        Metric.of(
            f"{base}_iops",
            T("storage.diskspd.metric.iops", **names),
            "IOPS",
            Better.HIGHER,
            [r.iops for r in runs],
        )
    )
    avg = [r.avg_latency_ms * MS_TO_US for r in runs if r.avg_latency_ms is not None]
    if avg:
        out.append(
            Metric.of(
                f"{base}_lat_avg",
                T("storage.diskspd.metric.lat_avg", **names),
                "us",
                Better.LOWER,
                avg,
            )
        )
    if profile.key == LATENCY_PROFILE:
        for pct in LATENCY_PERCENTILES:
            values = [r.percentiles_ms[pct] * MS_TO_US for r in runs if pct in r.percentiles_ms]
            if values:
                label = f"{pct:g}".replace(".", "_")
                out.append(
                    Metric.of(
                        f"{base}_lat_p{label}",
                        T("storage.diskspd.metric.lat_pct", pct=pct, **names),
                        "us",
                        Better.LOWER,
                        values,
                    )
                )
    return out


def run_target(
    ctx: Context, exe: Path, target: targets.Target
) -> tuple[list[Metric], dict[str, Any]]:
    size = ctx.param(DISKSPD_FILE_MIB) * MIB
    targets.require_space(target, size)
    info = targets.volume_info(ctx, target)
    duration, warmup = ctx.param(DISKSPD_DURATION_S), ctx.param(DISKSPD_WARMUP_S)
    runs = ctx.param(DISKSPD_RUNS)
    timeout = duration + warmup + DISKSPD_TIMEOUT_SLACK_S
    metrics: list[Metric] = []
    with targets.scratch(ctx, target, "diskspd") as folder:
        file = folder / "diskspd.dat"
        ctx.progress(
            T("storage.diskspd.progress.prepare", target=target.label, size_mib=size // MIB)
        )
        prepare_file(file, size)
        for profile in PROFILES:
            for mode in MODES:
                ctx.progress(
                    T(
                        "storage.diskspd.progress.profile",
                        target=target.label,
                        profile=profile.label,
                        mode=MODE_TEXT[mode],
                        runs=runs,
                    )
                )
                results = []
                for i in range(runs):
                    log = ctx.raw_dir / f"{target.prefix}{profile.key}_{mode}_{i + 1}.log"
                    args = command(exe, file, profile, mode, duration, warmup)
                    results.append(parse(proc.run(args, timeout_s=timeout, log_to=log).stdout))
                metrics += _metrics(target.prefix, profile, mode, results)
    return metrics, info


def findings(prefix: str, metrics: list[Metric], info: dict[str, Any]) -> list[Finding]:
    seq = next((m for m in metrics if m.key == f"{prefix}seq1m_q8t1_read"), None)
    if seq is None or str(info.get("bus_type", "")).upper() != "NVME":
        return []
    if seq.value >= NVME_SEQ_READ_WARN_MB_S:
        return []
    return [
        Finding(
            "storage.nvme_slow_seq_read",
            Severity.WARNING,
            AREA,
            T(
                "storage.diskspd.finding.nvme_slow_seq_read.message",
                target=str(info.get("target")),
                speed=seq.value,
            ),
            evidence=T(
                "storage.diskspd.finding.nvme_slow_seq_read.evidence",
                speed=seq.value,
                model=str(info.get("disk_model")),
            ),
            recommendation=T("storage.diskspd.finding.nvme_slow_seq_read.recommendation"),
            source=T(
                "storage.diskspd.finding.nvme_slow_seq_read.source", limit=NVME_SEQ_READ_WARN_MB_S
            ),
        )
    ]


def workload(ctx: Context) -> dict[str, Any]:
    """Every parameter that defines what the metrics measure (same keys = same workload)."""
    return {
        "file_mib": ctx.param(DISKSPD_FILE_MIB),
        "duration_s": ctx.param(DISKSPD_DURATION_S),
        "warmup_s": ctx.param(DISKSPD_WARMUP_S),
        "runs": ctx.param(DISKSPD_RUNS),
        "profiles": ",".join(p.key for p in PROFILES),
        "random_buffer_mib": DISKSPD_RANDOM_BUFFER_MIB,
    }


def run(ctx: Context) -> Outcome:
    exe = ctx.tools.path(TOOL_ID)

    def measure(target: targets.Target) -> tuple[list[Metric], dict[str, Any], list[Finding]]:
        metrics, info = run_target(ctx, exe, target)
        return metrics, info, findings(target.prefix, metrics, info)

    done, skipped = targets.run_each(ctx, measure)
    return Outcome(
        metrics=[m for metrics, _, _ in done for m in metrics],
        info={
            "targets": [info for _, info, _ in done],
            "skipped_targets": skipped,
            "flags": T("storage.diskspd.info.flags"),
            "workload": workload(ctx),
        },
        findings=[f for _, _, found in done for f in found],
    )
