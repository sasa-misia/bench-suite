"""Scores: how a run compares with a reference run, whose score is 100 by definition.

No absolute scale is invented: a score is 100 × the "goodness ratio" to the reference (new/ref
when higher is better, ref/new when lower is better), so 120 means 20% better. Ratios are
combined with geometric means — the SPEC way, no weights — first inside each benchmark, then
across the benchmarks of a module, then across modules: a benchmark with many metrics counts as
much as one with a single metric. Only metrics that measured the same workload are combined.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from typing import TypeVar

from benchsuite.core.conditions import was_in_standby
from benchsuite.core.i18n import T, UserText
from benchsuite.core.model import BenchResult, Better, Metric
from benchsuite.core.registry import DomainKind, Registry
from benchsuite.core.results import RunRecord
from benchsuite.core.stats import compare, geomean

REFERENCE_SCORE = 100.0
K = TypeVar("K")


@dataclass(frozen=True)
class MetricDelta:
    bench_id: str
    domain: str
    metric: Metric  # the candidate's metric
    ref: Metric
    delta_pct: float
    significant: bool
    ratio: float | None  # goodness ratio (>1 = candidate better); None for info metrics

    @property
    def verdict(self) -> str:
        """Also for what has no ratio: from 10 misses to 0 is better, not "the same"."""
        if not self.significant:
            return "same"
        if self.metric.better is Better.INFO:
            return "changed"
        is_higher = self.metric.value > self.ref.value
        return "better" if is_higher == (self.metric.better is Better.HIGHER) else "worse"


@dataclass(frozen=True)
class NotComparable:
    bench_id: str
    reason: UserText


@dataclass(frozen=True)
class Scores:
    """Scores of one run against a reference; a module without comparable metrics is absent."""

    overall: float | None
    domains: Mapping[str, float]
    metrics: int  # how many metrics the scores combine
    not_comparable: tuple[NotComparable, ...]


def same_workload(ref: RunRecord, ref_r: BenchResult, cand: RunRecord, cand_r: BenchResult) -> bool:
    w_ref, w_cand = ref_r.info.get("workload"), cand_r.info.get("workload")
    if isinstance(w_ref, dict) and isinstance(w_cand, dict):
        return w_ref == w_cand
    return ref.meta.level == cand.meta.level


def goodness(ref: Metric, cand: Metric) -> float | None:
    """>1 when the candidate is better. A ratio needs two positive values: a count of zero
    misses cannot be compared this way and stays out of the scores."""
    if ref.better == Better.INFO or ref.value <= 0 or cand.value <= 0:
        return None
    return cand.value / ref.value if ref.better == Better.HIGHER else ref.value / cand.value


def deltas(ref: RunRecord, cand: RunRecord) -> tuple[list[MetricDelta], list[NotComparable]]:
    out: list[MetricDelta] = []
    skipped: list[NotComparable] = []
    for r_ref in ref.results:
        r_cand = cand.result(r_ref.bench_id)
        if r_cand is None or not r_ref.metrics or not r_cand.metrics:
            continue
        if r_ref.info.get("device") != r_cand.info.get("device"):
            # The device a test measured (`info["device"]`, the audio tests): the speakers of
            # one PC against the HDMI audio of another say nothing about either PC. Assumption:
            # Windows names a device the same way on both PCs; when the name differs (system
            # language, a "2- " prefix with two of them connected) they are not compared.
            skipped.append(NotComparable(r_ref.bench_id, T("compare.different_device")))
            continue
        if not same_workload(ref, r_ref, cand, r_cand):
            skipped.append(NotComparable(r_ref.bench_id, T("compare.different_workload")))
            continue
        if was_in_standby(r_ref.conditions) or was_in_standby(r_cand.conditions):
            skipped.append(NotComparable(r_ref.bench_id, T("compare.in_standby")))
            continue
        cand_metrics = {m.key: m for m in r_cand.metrics}
        for m_ref in r_ref.metrics:
            m_cand = cand_metrics.get(m_ref.key)
            if m_cand is None or m_cand.unit != m_ref.unit:
                continue
            diff = compare(m_ref.summary, m_cand.summary)
            out.append(
                MetricDelta(
                    r_ref.bench_id,
                    r_ref.domain,
                    m_cand,
                    m_ref,
                    diff.delta_pct,
                    diff.significant,
                    goodness(m_ref, m_cand),
                )
            )
    return out, skipped


def _grouped_geomean(pairs: Iterable[tuple[K, float]]) -> dict[K, float]:
    groups: dict[K, list[float]] = {}
    for key, value in pairs:
        groups.setdefault(key, []).append(value)
    return {key: geomean(values) for key, values in groups.items()}


def bench_scores(items: Iterable[MetricDelta], reg: Registry) -> dict[tuple[str, str], float]:
    """Score of each benchmark, keyed by (module, benchmark): the geometric mean of its metric
    ratios × 100. The state of the PC is not a performance; benchmarks of a device the user
    chose (`Benchmark.scored` False) say how that device behaves: neither is scored."""
    kinds = {d.id: d.kind for d in reg.domains}
    unscored = {b.id for b in reg.benchmarks if not b.scored}
    used = [
        d
        for d in items
        if kinds.get(d.domain) not in (None, DomainKind.STATE) and d.bench_id not in unscored
    ]
    ratios = _grouped_geomean(((d.domain, d.bench_id), d.ratio) for d in used if d.ratio)
    return {key: value * REFERENCE_SCORE for key, value in ratios.items()}


def score(items: Iterable[MetricDelta], reg: Registry) -> tuple[float | None, dict[str, float]]:
    """Overall and per-module scores, from the benchmark scores. The network measures the
    connection: it has its module score but does not count in the overall score."""
    kinds = {d.id: d.kind for d in reg.domains}
    benches = bench_scores(items, reg)
    scored = _grouped_geomean((domain, value) for (domain, _), value in benches.items())
    counted = [v for d, v in scored.items() if kinds[d] is DomainKind.PERFORMANCE]
    return (geomean(counted) if counted else None), scored


def scores(ref: RunRecord, cand: RunRecord, reg: Registry) -> Scores:
    items, skipped = deltas(ref, cand)
    overall, domains = score(items, reg)
    used = sum(1 for d in items if d.ratio and d.domain in domains)
    return Scores(overall, domains, used, tuple(skipped))
