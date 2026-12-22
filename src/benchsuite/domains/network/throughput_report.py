"""Metrics and findings of network.throughput from the measured runs (pure)."""

from __future__ import annotations

from typing import Any

from benchsuite.core.i18n import T
from benchsuite.core.model import Better, Finding, Metric, Outcome, Severity
from benchsuite.domains.network.meter import RunResult, Transfer
from benchsuite.parameters.network import BUFFERBLOAT_WARN_MS, SPEED_HOST

AREA = "network"
# (metric key, direction name used in info keys, finding ids and catalog keys)
DIRECTIONS = (("down", "download"), ("up", "upload"))
DIRECTION_TEXT = {
    "download": T("network.throughput.direction.download"),
    "upload": T("network.throughput.direction.upload"),
}


def outcome(runs: list[RunResult], workload: dict[str, Any]) -> Outcome:
    """One sample per run for every metric (the median of that run's probes): repeats."""
    metrics: list[Metric] = [
        Metric.of(
            "idle_rtt",
            T("network.throughput.metric.idle_rtt", host=SPEED_HOST),
            "ms",
            Better.LOWER,
            [r.idle_ms for r in runs],
        )
    ]
    findings: list[Finding] = []
    info: dict[str, Any] = {
        "workload": workload,
        "upload_counting": T("network.throughput.info.upload_counting"),
        "loaded_probe": T("network.throughput.info.loaded_probe"),
    }
    for key, name in DIRECTIONS:
        pairs = [(r.idle_ms, r.down if key == "down" else r.up) for r in runs]
        m, f, i = _direction(key, name, pairs)
        metrics += m
        findings += f
        info.update(i)
    return Outcome(metrics=metrics, info=info, findings=findings)


def _direction(
    key: str, name: str, pairs: list[tuple[float, Transfer]]
) -> tuple[list[Metric], list[Finding], dict[str, Any]]:
    direction = DIRECTION_TEXT[name]
    metrics: list[Metric] = []
    findings: list[Finding] = []
    transfers = [t for _, t in pairs]
    # A transfer that lost a stream carried less traffic than asked: neither its speed nor its
    # latency under load is the connection's. It is left out and its errors are in the info.
    pairs = [(idle, t) for idle, t in pairs if not t.errors]
    speeds = [t.mbit_s for _, t in pairs if t.mbit_s is not None]
    if speeds:
        metrics.append(
            Metric.of(
                key,
                T("network.throughput.metric.speed", direction=direction),
                "Mbit/s",
                Better.HIGHER,
                speeds,
            )
        )
    loaded = [t.loaded_median_ms for _, t in pairs if t.loaded_median_ms is not None]
    if loaded:
        metrics.append(
            Metric.of(
                f"loaded_rtt_{key}",
                T("network.throughput.metric.loaded_rtt", direction=direction),
                "ms",
                Better.LOWER,
                loaded,
            )
        )
    bloat = [t.loaded_median_ms - idle for idle, t in pairs if t.loaded_median_ms is not None]
    if bloat:
        metric = Metric.of(
            f"bufferbloat_{key}",
            T("network.throughput.metric.bufferbloat", direction=direction),
            "ms",
            Better.LOWER,
            bloat,
            note=T("network.throughput.note.bufferbloat"),
        )
        metrics.append(metric)
        findings += _bufferbloat(name, metric)
    info: dict[str, Any] = {
        f"{name}_bytes": sum(t.total_bytes for t in transfers),
        f"{name}_loaded_probe_failures": sum(t.loaded_failures for t in transfers),
    }
    errors = [e for t in transfers for e in t.errors]
    if errors:
        info[f"{name}_errors"] = errors
        info[f"{name}_transfers_left_out"] = len(transfers) - len(pairs)
    if not speeds:
        findings.append(
            Finding(
                f"network.no_{key}",
                Severity.WARNING,
                AREA,
                T("network.throughput.finding.no_data.message", direction=direction),
                evidence=T(
                    "network.throughput.finding.no_data.evidence",
                    runs=len(transfers),
                    errors=errors[:3] or "-",
                ),
                recommendation=T(
                    "network.throughput.finding.no_data.recommendation", host=SPEED_HOST
                ),
                source=T("network.throughput.finding.no_data.source"),
            )
        )
    return metrics, findings, info


def _bufferbloat(name: str, metric: Metric) -> list[Finding]:
    if metric.value <= BUFFERBLOAT_WARN_MS:
        return []
    return [
        Finding(
            f"network.bufferbloat_{name}",
            Severity.WARNING,
            AREA,
            T(
                "network.throughput.finding.bufferbloat.message",
                direction=DIRECTION_TEXT[name],
                added=metric.value,
            ),
            evidence=T(
                "network.throughput.finding.bufferbloat.evidence",
                samples=[round(v) for v in metric.samples],
            ),
            recommendation=T("network.throughput.finding.bufferbloat.recommendation"),
            source=T("network.throughput.finding.bufferbloat.source", limit=BUFFERBLOAT_WARN_MS),
        )
    ]
