"""Scores: how a run compares with a reference run, whose score is 100 by definition.

No absolute scale is invented: a score is 100 × the "goodness ratio" to the reference (new/ref
when higher is better, ref/new when lower is better), so 120 means 20% better. Ratios are
combined with geometric means — the SPEC way, no weights — first inside each benchmark, then
across the benchmarks of a module, then across modules: a benchmark with many metrics counts as
much as one with a single metric. Only metrics that measured the same workload are combined.
"""

from __future__ import annotations

import math
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, replace
from typing import Any, TypeVar

from benchsuite.core.conditions import was_in_standby, was_too_busy
from benchsuite.core.i18n import T, Text, UserText
from benchsuite.core.model import BenchResult, Better, Metric
from benchsuite.core.registry import DomainKind, Registry
from benchsuite.core.results import RunRecord
from benchsuite.core.scheduling import off_target, out_of_power_saving
from benchsuite.core.stats import compare, geomean
from benchsuite.parameters.report import NEUTRAL_METRICS
from benchsuite.parameters.stats import BUSY_NOT_COMPARED_PCT, WORKLOAD_SIZE_TOLERANCE_PCT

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
    tests: int  # how many benchmarks the scores combine
    tests_total: int  # how many it could be: scored ones measured by at least one of the runs
    not_comparable: tuple[NotComparable, ...]
    # Tests out of the overall score because not every run of a comparison has them.
    not_shared: tuple[str, ...] = ()


def _same_metric_workload(a: BenchResult, b: BenchResult, key: str) -> bool:
    """What defines one metric only (`info["metric_workload"][key]`): the length of the test on
    that drive, the probe behind that latency. Other metrics of the test still compare. Sizes
    are equal within WORKLOAD_SIZE_TOLERANCE_PCT: free space is never the same twice."""
    of_a, of_b = (r.info.get("metric_workload", {}).get(key, {}) for r in (a, b))
    return of_a.keys() == of_b.keys() and all(_same_value(of_a[k], of_b[k]) for k in of_a)


def _same_value(a: Any, b: Any) -> bool:
    if isinstance(a, float) and isinstance(b, float):
        return math.isclose(a, b, rel_tol=WORKLOAD_SIZE_TOLERANCE_PCT / 100)
    return bool(a == b)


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


def _why_not_compared(
    ref: RunRecord, a: BenchResult, cand: RunRecord, b: BenchResult, is_state: bool
) -> Text | None:
    """The reason two results of one benchmark do not compare, or None. The state of the PC
    (settings, installed programs) is the same on battery or while other programs run."""
    if a.info.get("device") != b.info.get("device"):
        # The device a test measured (`info["device"]`, the audio tests): the speakers of
        # one PC against the HDMI audio of another say nothing about either PC. Assumption:
        # Windows names a device the same way on both PCs; when the name differs (system
        # language, a "2- " prefix with two of them connected) they are not compared.
        return T("compare.different_device")
    if not same_workload(ref, a, cand, b):
        return T("compare.different_workload")
    if was_in_standby(a.conditions) or was_in_standby(b.conditions):
        return T("compare.in_standby")
    if is_state:
        return None
    # None is a PC with no battery, or a system that does not say: assumed on mains power.
    if bool(a.conditions.get("on_battery")) != bool(b.conditions.get("on_battery")):
        return T("compare.on_battery")
    if off_target(a.conditions) or off_target(b.conditions):
        return T("compare.other_priority")
    # On mains power Windows slows programs down little; on battery it can matter, and runs from
    # before 2026-12-29 left it to Windows.
    if a.conditions.get("on_battery") and (
        out_of_power_saving(a.conditions) != out_of_power_saving(b.conditions)
    ):
        return T("compare.power_saving_on_battery")
    if was_too_busy(a.conditions) or was_too_busy(b.conditions):
        return T("compare.too_busy", limit=BUSY_NOT_COMPARED_PCT)
    return None


def deltas(
    ref: RunRecord, cand: RunRecord, reg: Registry
) -> tuple[list[MetricDelta], list[NotComparable]]:
    out: list[MetricDelta] = []
    skipped: list[NotComparable] = []
    states = {d.id for d in reg.domains if d.kind is DomainKind.STATE}
    for r_ref in ref.results:
        r_cand = cand.result(r_ref.bench_id)
        if r_cand is None or not r_ref.metrics or not r_cand.metrics:
            continue
        why = _why_not_compared(ref, r_ref, cand, r_cand, r_ref.domain in states)
        if why is not None:
            skipped.append(NotComparable(r_ref.bench_id, why))
            continue
        unequal: list[str] = []
        cand_metrics = {m.key: m for m in r_cand.metrics}
        for m_ref in r_ref.metrics:
            m_cand = cand_metrics.get(m_ref.key)
            if m_cand is None or m_cand.unit != m_ref.unit:
                continue
            if not _same_metric_workload(r_ref, r_cand, m_ref.key):
                unequal.append(m_ref.key)
                continue
            if (r_ref.bench_id, m_ref.key) in NEUTRAL_METRICS:
                m_ref, m_cand = (replace(m, better=Better.INFO) for m in (m_ref, m_cand))  # noqa: PLW2901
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
        if unequal:
            what = f"{r_ref.bench_id} ({', '.join(unequal)})"
            skipped.append(NotComparable(what, T("compare.different_workload")))
    return out, skipped


def _grouped_geomean(pairs: Iterable[tuple[K, float]]) -> dict[K, float]:
    groups: dict[K, list[float]] = {}
    for key, value in pairs:
        groups.setdefault(key, []).append(value)
    return {key: geomean(values) for key, values in groups.items()}


def _scorable(bench_id: str, domain: str, reg: Registry) -> bool:
    """The state of the PC is not a performance; benchmarks of something the user chose, an
    audio device or a game (`Benchmark.scored` False), say how that behaves."""
    kinds = {d.id: d.kind for d in reg.domains}
    unscored = {b.id for b in reg.benchmarks if not b.scored}
    return kinds.get(domain) not in (None, DomainKind.STATE) and bench_id not in unscored


def bench_scores(items: Iterable[MetricDelta], reg: Registry) -> dict[tuple[str, str], float]:
    """Score of each benchmark, keyed by (module, benchmark): the geometric mean of its metric
    ratios × 100."""
    used = [d for d in items if _scorable(d.bench_id, d.domain, reg)]
    ratios = _grouped_geomean(((d.domain, d.bench_id), d.ratio) for d in used if d.ratio)
    return {key: value * REFERENCE_SCORE for key, value in ratios.items()}


def score(
    items: Iterable[MetricDelta], reg: Registry, overall_of: frozenset[str] | None = None
) -> tuple[float | None, dict[str, float]]:
    """Overall and per-module scores, from the benchmark scores. The network measures the
    connection: it has its module score but does not count in the overall score. `overall_of`:
    the modules the overall score may use (None: all)."""
    kinds = {d.id: d.kind for d in reg.domains}
    benches = bench_scores(items, reg)
    scored = _grouped_geomean((domain, value) for (domain, _), value in benches.items())
    counted = [
        v
        for d, v in scored.items()
        if kinds[d] is DomainKind.PERFORMANCE and (overall_of is None or d in overall_of)
    ]
    return (geomean(counted) if counted else None), scored


def _measured(record: RunRecord, reg: Registry) -> set[str]:
    return {
        r.bench_id for r in record.results if r.metrics and _scorable(r.bench_id, r.domain, reg)
    }


def _scores(
    ref: RunRecord, cand: RunRecord, reg: Registry, items: list[MetricDelta],
    skipped: list[NotComparable], overall_of: frozenset[str] | None = None,
) -> Scores:  # fmt: skip
    overall, domains = score(items, reg, overall_of)
    used = [
        d
        for d in items
        if d.ratio
        and _scorable(d.bench_id, d.domain, reg)
        and (overall_of is None or d.domain in overall_of)  # the tests behind the overall score
    ]
    return Scores(
        overall,
        domains,
        metrics=len(used),
        tests=len({d.bench_id for d in used}),
        tests_total=len(_measured(ref, reg) | _measured(cand, reg)),
        not_comparable=tuple(skipped),
    )


def scores(ref: RunRecord, cand: RunRecord, reg: Registry) -> Scores:
    items, skipped = deltas(ref, cand, reg)
    return _scores(ref, cand, reg, items, skipped)


def common_scores(ref: RunRecord, runs: Sequence[RunRecord], reg: Registry) -> list[Scores]:
    """The scores of several runs, over the same metrics for all of them: a ranking of numbers
    that cover different tests would rank the tests, not the PCs. Inside a module: the metrics
    common to every run that has that module. Overall: the modules every run has (a run with no
    comparable performance at all has no score and does not narrow the others)."""
    pairs = [deltas(ref, r, reg) for r in runs]
    kept = [
        [d for d in items if d.ratio and _scorable(d.bench_id, d.domain, reg)] for items, _ in pairs
    ]
    performance = {d.id for d in reg.domains if d.kind is DomainKind.PERFORMANCE}
    keys: dict[str, set[tuple[str, str]]] = {}
    for items in kept:
        for domain in {d.domain for d in items}:
            own = {(d.bench_id, d.metric.key) for d in items if d.domain == domain}
            keys[domain] = keys[domain] & own if domain in keys else own
    shared = [[d for d in items if (d.bench_id, d.metric.key) in keys[d.domain]] for items in kept]
    modules = [m for items in shared if (m := {d.domain for d in items} & performance)]
    overall_of = frozenset(set.intersection(*modules)) if modules else frozenset()
    used = {(d.bench_id, d.metric.key) for items in shared for d in items if d.domain in overall_of}
    dropped = {
        d.bench_id
        for items in kept
        for d in items
        if d.domain in performance and (d.bench_id, d.metric.key) not in used
    }
    return [
        replace(_scores(ref, r, reg, items, skipped, overall_of), not_shared=tuple(sorted(dropped)))
        for r, items, (_, skipped) in zip(runs, shared, pairs, strict=True)
    ]
