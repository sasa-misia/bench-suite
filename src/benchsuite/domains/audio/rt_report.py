"""AudioRtProbe JSON → metrics, findings and the ladder table (pure functions, tested on a
recorded probe output)."""

from __future__ import annotations

import statistics
from collections.abc import Mapping
from typing import Any

from benchsuite.core.i18n import T
from benchsuite.core.model import Better, Finding, Metric, Severity
from benchsuite.core.proc import as_list
from benchsuite.parameters.audio import (
    DPC_CPU_WARN_PCT,
    DPC_TOTAL_WARN_PCT,
    DSP_LOAD_TOLERANCE_PCT,
    LIVE_BUFFER_MAX,
    LOW_LATENCY_BUFFER_MAX,
    MS_PER_S,
    TIMER_LATE_WARN_US,
)

AREA = "audio"
STATS = {
    "p99": T("audio.dsp_rt.stat.p99"),
    "p999": T("audio.dsp_rt.stat.p999"),
    "max": T("audio.dsp_rt.stat.max"),
}
DPC_KINDS = {"dpc": T("audio.dsp_rt.kind.dpc"), "isr": T("audio.dsp_rt.kind.isr")}
PHASES = {"baseline": T("audio.dsp_rt.phase.baseline"), "load": T("audio.dsp_rt.phase.load")}
LOAD_FIELDS = ("load_avg_pct", "load_p50_pct")


def _runs(data: Mapping[str, Any]) -> list[Mapping[str, Any]]:
    runs: list[Mapping[str, Any]] = as_list(data.get("runs"))
    return runs


def ladder_by_buffer(data: Mapping[str, Any]) -> dict[int, list[Mapping[str, Any]]]:
    out: dict[int, list[Mapping[str, Any]]] = {}
    for run in _runs(data):
        for step in run["ladder"]:
            out.setdefault(int(step["buffer"]), []).append(step)
    return out


def chains_by_buffer(data: Mapping[str, Any]) -> dict[int, list[float]]:
    out: dict[int, list[float]] = {}
    for run in _runs(data):
        for step in run["chains"]:
            out.setdefault(int(step["buffer"]), []).append(float(step["tracks"]))
    return out


def _has_load(steps: list[Mapping[str, Any]]) -> bool:
    """Probe v3+ reports the achieved load; older recordings do not (absent, never invented)."""
    return all(all(f in s for f in LOAD_FIELDS) for s in steps)


def ladder_table(data: Mapping[str, Any]) -> list[dict[str, Any]]:
    """One row per buffer size (medians over runs) for the report."""
    rows: list[dict[str, Any]] = []
    for buf, steps in sorted(ladder_by_buffer(data).items()):
        row: dict[str, Any] = {
            "buffer": buf,
            "period_ms": round(buf / data["rate"] * MS_PER_S, 2),
            "load_target_pct": data["load_pct"],
        }
        if _has_load(steps):
            row["load_avg_pct"] = round(statistics.median(s["load_avg_pct"] for s in steps), 1)
            row["load_p50_pct"] = round(statistics.median(s["load_p50_pct"] for s in steps), 1)
        if all("stages_per_sample_min" in s for s in steps):
            row["stages_min"] = min(int(s["stages_per_sample_min"]) for s in steps)
            row["stages_max"] = max(int(s["stages_per_sample_max"]) for s in steps)
        row["done_p99_pct"] = round(statistics.median(s["done_pct_p99"] for s in steps), 1)
        row["misses"] = sum(int(s["misses"]) for s in steps)
        rows.append(row)
    return rows


def metrics(data: Mapping[str, Any]) -> list[Metric]:
    out: list[Metric] = []
    load = data["load_pct"]
    for buf, steps in sorted(ladder_by_buffer(data).items()):
        ms = buf / data["rate"] * MS_PER_S
        note = T("audio.dsp_rt.note.done", load=load)
        for stat, stat_text in STATS.items():
            out.append(
                Metric.of(
                    f"b{buf}_done_{stat}_pct",
                    T("audio.dsp_rt.metric.done", stat=stat_text, buffer=buf, ms=ms),
                    "%",
                    Better.LOWER,
                    [s[f"done_pct_{stat}"] for s in steps],
                    note,
                )
            )
        out.append(
            Metric.of(
                f"b{buf}_misses",
                T("audio.dsp_rt.metric.misses", buffer=buf, ms=ms),
                "count",
                Better.LOWER,
                [s["misses"] for s in steps],
                T("audio.dsp_rt.note.misses", callbacks=steps[0]["callbacks"]),
            )
        )
        if _has_load(steps):
            out.append(
                Metric.of(
                    f"b{buf}_load_avg_pct",
                    T("audio.dsp_rt.metric.load_avg", buffer=buf, ms=ms),
                    "%",
                    Better.INFO,
                    [s["load_avg_pct"] for s in steps],
                    T("audio.dsp_rt.note.load_avg", load=load),
                )
            )
    for buf, tracks in sorted(chains_by_buffer(data).items()):
        out.append(
            Metric.of(
                f"chains_{buf}",
                T("audio.dsp_rt.metric.chains", buffer=buf),
                "chains",
                Better.HIGHER,
                tracks,
                T(
                    "audio.dsp_rt.note.chains",
                    budget=data["budget_pct"],
                    threads=data["logical_cpus"],
                ),
            )
        )
    timer = data.get("timer")
    if timer:
        for stat, stat_text in STATS.items():
            out.append(
                Metric.of(
                    f"timer_late_{stat}_us",
                    T("audio.dsp_rt.metric.timer_late", stat=stat_text),
                    "us",
                    Better.LOWER,
                    timer[f"late_us_{stat}"],
                    T("audio.dsp_rt.note.timer", period=timer["period_us"], count=timer["count"]),
                )
            )
    out.extend(_dpc_metrics(data))
    return out


def _dpc_metrics(data: Mapping[str, Any]) -> list[Metric]:
    dpc = data.get("dpc") or {}
    out: list[Metric] = []
    for phase, phase_text in PHASES.items():
        stats = dpc.get(phase) or {}
        if not stats.get("samples"):
            continue
        for key, kind_text in DPC_KINDS.items():
            names = {"kind": kind_text, "phase": phase_text}
            out.append(
                Metric.of(
                    f"{key}_cpu_max_{phase}_pct",
                    T("audio.dsp_rt.metric.dpc_cpu_max", **names),
                    "%",
                    Better.LOWER,
                    stats[f"{key}_cpu_max_pct"],
                    T(
                        "audio.dsp_rt.note.dpc_cpu_max",
                        cpu=stats[f"{key}_cpu_max_instance"],
                        samples=stats["samples"],
                    ),
                )
            )
            out.append(
                Metric.of(
                    f"{key}_total_avg_{phase}_pct",
                    T("audio.dsp_rt.metric.dpc_total_avg", **names),
                    "%",
                    Better.LOWER,
                    stats[f"{key}_total_avg_pct"],
                )
            )
    return out


def findings(data: Mapping[str, Any]) -> list[Finding]:
    out: list[Finding] = []
    out.extend(_miss_findings(data))
    out.extend(_load_findings(data))
    out.extend(_timer_findings(data))
    out.extend(_dpc_findings(data))
    if data.get("mmcss") is False:
        out.append(
            Finding(
                "audio.mmcss_unavailable",
                Severity.WARNING,
                AREA,
                T("audio.dsp_rt.finding.mmcss.message"),
                evidence=T("audio.dsp_rt.finding.mmcss.evidence"),
                recommendation=T("audio.dsp_rt.finding.mmcss.recommendation"),
                source=T("audio.dsp_rt.finding.mmcss.source"),
            )
        )
    return out


def _miss_findings(data: Mapping[str, Any]) -> list[Finding]:
    failing = {
        buf: sum(s["misses"] for s in steps)
        for buf, steps in ladder_by_buffer(data).items()
        if sum(s["misses"] for s in steps) > 0 and buf <= LIVE_BUFFER_MAX
    }
    if not failing:
        return []
    worst = max(failing)
    severity = Severity.CRITICAL if worst > LOW_LATENCY_BUFFER_MAX else Severity.WARNING
    return [
        Finding(
            "audio.deadline_misses",
            severity,
            AREA,
            T("audio.dsp_rt.finding.misses.message", load=data["load_pct"], buffer=worst),
            evidence=T(
                "audio.dsp_rt.finding.misses.evidence",
                items=[
                    T("audio.dsp_rt.evidence.misses", buffer=b, misses=n)
                    for b, n in sorted(failing.items())
                ],
            ),
            recommendation=T("audio.dsp_rt.fix_rt"),
            source=T("audio.dsp_rt.source.latency"),
        )
    ]


def _load_findings(data: Mapping[str, Any]) -> list[Finding]:
    """The ladder's DSP load is a target; when the achieved mean load is off by more than the
    tolerance (a busy or throttling machine), the miss counts are not at the nominal load."""
    target = float(data["load_pct"])
    off = [
        row
        for row in ladder_table(data)
        if "load_avg_pct" in row and abs(row["load_avg_pct"] - target) > DSP_LOAD_TOLERANCE_PCT
    ]
    if not off:
        return []
    return [
        Finding(
            "audio.dsp_load_off_target",
            Severity.INFO,
            AREA,
            T("audio.dsp_rt.finding.load.message", target=target),
            evidence=T(
                "audio.dsp_rt.finding.load.evidence",
                items=[
                    T(
                        "audio.dsp_rt.evidence.load",
                        buffer=row["buffer"],
                        avg=row["load_avg_pct"],
                        p50=row["load_p50_pct"],
                    )
                    for row in off
                ],
            ),
            recommendation=T("audio.dsp_rt.finding.load.recommendation"),
            source=T("audio.dsp_rt.finding.load.source", tolerance=DSP_LOAD_TOLERANCE_PCT),
        )
    ]


def _timer_findings(data: Mapping[str, Any]) -> list[Finding]:
    timer = data.get("timer")
    if not timer or timer["late_us_p999"] <= TIMER_LATE_WARN_US:
        return []
    return [
        Finding(
            "audio.timer_jitter",
            Severity.WARNING,
            AREA,
            T("audio.dsp_rt.finding.timer.message"),
            evidence=T(
                "audio.dsp_rt.finding.timer.evidence",
                p999=timer["late_us_p999"],
                max=timer["late_us_max"],
                limit=TIMER_LATE_WARN_US,
            ),
            recommendation=T("audio.dsp_rt.fix_rt"),
            source=T("audio.dsp_rt.finding.timer.source", dpc_source=T("audio.dsp_rt.source.dpc")),
        )
    ]


def _dpc_findings(data: Mapping[str, Any]) -> list[Finding]:
    dpc = data.get("dpc") or {}
    hits = []
    for phase, stats in dpc.items():
        if not stats.get("samples"):
            continue
        for key in DPC_KINDS:
            cpu = stats[f"{key}_cpu_max_pct"]
            total = stats[f"{key}_total_avg_pct"]
            if cpu > DPC_CPU_WARN_PCT or total > DPC_TOTAL_WARN_PCT:
                hits.append(
                    T(
                        "audio.dsp_rt.evidence.dpc",
                        kind=key.upper(),
                        phase=PHASES.get(phase, phase),
                        cpu=stats[f"{key}_cpu_max_instance"],
                        cpu_pct=cpu,
                        total_pct=total,
                    )
                )
    if not hits:
        return []
    return [
        Finding(
            "audio.dpc_isr_high",
            Severity.WARNING,
            AREA,
            T("audio.dsp_rt.finding.dpc.message"),
            evidence=T(
                "audio.dsp_rt.finding.dpc.evidence",
                items=hits,
                cpu_limit=DPC_CPU_WARN_PCT,
                total_limit=DPC_TOTAL_WARN_PCT,
            ),
            recommendation=T(
                "audio.dsp_rt.finding.dpc.recommendation", fix=T("audio.dsp_rt.fix_rt")
            ),
            source=T("audio.dsp_rt.source.dpc"),
        )
    ]
