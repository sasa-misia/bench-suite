"""Pure analysis of the sustained-load curve: initial vs sustained throughput, throttling."""

from __future__ import annotations

import math
import statistics
from collections.abc import Sequence
from dataclasses import dataclass

from benchsuite.core.i18n import T, Text
from benchsuite.core.model import Better, Finding, Metric, Severity
from benchsuite.core.stats import summarize

AREA = "cpu"  # domain id: the report shows the domain title


@dataclass(frozen=True)
class CurveAnalysis:
    initial: tuple[float, ...]  # per-second throughput in the initial window
    sustained: tuple[float, ...]  # per-second throughput in the last half
    drop_pct: float
    sustained_cv_pct: float | None
    minimum: float
    maximum: float


def analyze(
    curve: Sequence[float], sample_s: float, settle_s: float, initial_s: float
) -> CurveAnalysis:
    """`curve` holds one throughput value per sample interval, from the start of the load."""
    settle = math.ceil(settle_s / sample_s)
    window = max(1, math.ceil(initial_s / sample_s))
    usable = list(curve[settle:])
    if len(usable) < 2 * window:
        raise ValueError(
            f"curve too short: {len(curve)} samples, need {settle + 2 * window} "
            f"({settle_s}s settle + 2 x {initial_s}s window)"
        )
    initial = tuple(usable[:window])
    sustained = tuple(usable[len(usable) // 2 :])
    first = statistics.median(initial)
    last = statistics.median(sustained)
    return CurveAnalysis(
        initial=initial,
        sustained=sustained,
        drop_pct=(first - last) / first * 100,
        sustained_cv_pct=summarize(sustained).cv_pct,
        minimum=min(usable),
        maximum=max(usable),
    )


def metrics_for(a: CurveAnalysis, unit: str) -> list[Metric]:
    """Initial and sustained throughput are per-second observations of one load (a series);
    drop, minimum and maximum are single values derived from the whole curve. The drop is a ratio
    of two speeds already scored: neutral (scoring it, 2% against 0.2% would count as 10 times)."""
    return [
        Metric.of(
            "initial", T("cpu.sustained.metric.initial"), unit, Better.HIGHER, a.initial,
            series=True,
        ),
        Metric.of(
            "sustained", T("cpu.sustained.metric.sustained"), unit, Better.HIGHER, a.sustained,
            series=True,
        ),
        Metric.of("drop", T("cpu.sustained.metric.drop"), "%", Better.INFO, a.drop_pct),
        Metric.of("min", T("cpu.sustained.metric.min"), unit, Better.HIGHER, a.minimum),
        Metric.of("max", T("cpu.sustained.metric.max"), unit, Better.HIGHER, a.maximum),
    ]  # fmt: skip


def _evidence(a: CurveAnalysis, on_battery: bool | None) -> Text:
    params = {
        "initial": statistics.median(a.initial),
        "sustained": statistics.median(a.sustained),
        "drop": a.drop_pct,
        "min": a.minimum,
        "max": a.maximum,
    }
    if on_battery:
        return T("cpu.sustained.finding.evidence_on_battery", **params)
    return T("cpu.sustained.finding.evidence", **params)


def findings_for(
    a: CurveAnalysis, drop_warn_pct: float, oscillation_warn_cv_pct: float, on_battery: bool | None
) -> list[Finding]:
    out: list[Finding] = []
    evidence = _evidence(a, on_battery)
    recommendation = T("cpu.sustained.finding.recommendation")
    if a.drop_pct > drop_warn_pct:
        out.append(
            Finding(
                "cpu.sustained_throttling",
                Severity.WARNING,
                AREA,
                T("cpu.sustained.finding.throttling.message", drop=a.drop_pct),
                evidence=evidence,
                recommendation=recommendation,
                source=T("cpu.sustained.finding.throttling.source", threshold=drop_warn_pct),
            )
        )
    cv = a.sustained_cv_pct
    if cv is not None and cv > oscillation_warn_cv_pct:
        out.append(
            Finding(
                "cpu.sustained_oscillation",
                Severity.WARNING,
                AREA,
                T("cpu.sustained.finding.oscillation.message", cv=cv),
                evidence=evidence,
                recommendation=recommendation,
                source=T(
                    "cpu.sustained.finding.oscillation.source", threshold=oscillation_warn_cv_pct
                ),
            )
        )
    return out
