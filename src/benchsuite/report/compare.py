"""Comparison of runs: the first run is the reference, every other run is measured against it.

Per metric: change of the median, and whether it is a real change (beyond the noise floor and
with non-overlapping confidence intervals of the medians). Metrics are compared only when they
measured the same workload: same `info["workload"]` (or, when a benchmark records none, the same
level); the others are listed as not comparable. Per domain: an index = geometric mean of the
"goodness ratios" (new/ref for higher-is-better, ref/new for lower-is-better) — the SPEC way to
combine heterogeneous metrics without inventing weights.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

from benchsuite.core.i18n import T, UserText
from benchsuite.core.model import BenchResult, Better, Metric
from benchsuite.core.paths import BenchPaths, safe_name
from benchsuite.core.registry import Registry
from benchsuite.core.results import RunRecord
from benchsuite.core.stats import compare, geomean
from benchsuite.parameters.report import COMPARISON_NAME_CHARS, COMPARISON_NAMED_RUNS
from benchsuite.report.blocks import domain_label, esc, html_table, md_table, metric_value, page, tr
from benchsuite.report.render import machine_lines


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
        if self.ratio is None or not self.significant:
            return "same"
        return "better" if self.ratio > 1 else "worse"


@dataclass(frozen=True)
class NotComparable:
    bench_id: str
    reason: UserText


def same_workload(ref: RunRecord, ref_r: BenchResult, cand: RunRecord, cand_r: BenchResult) -> bool:
    w_ref, w_cand = ref_r.info.get("workload"), cand_r.info.get("workload")
    if isinstance(w_ref, dict) and isinstance(w_cand, dict):
        return w_ref == w_cand
    return ref.meta.level == cand.meta.level


def deltas(ref: RunRecord, cand: RunRecord) -> tuple[list[MetricDelta], list[NotComparable]]:
    out: list[MetricDelta] = []
    skipped: list[NotComparable] = []
    for r_ref in ref.results:
        r_cand = cand.result(r_ref.bench_id)
        if r_cand is None or not r_ref.metrics or not r_cand.metrics:
            continue
        if not same_workload(ref, r_ref, cand, r_cand):
            skipped.append(NotComparable(r_ref.bench_id, T("compare.different_workload")))
            continue
        cand_metrics = {m.key: m for m in r_cand.metrics}
        for m_ref in r_ref.metrics:
            m_cand = cand_metrics.get(m_ref.key)
            if m_cand is None or m_cand.unit != m_ref.unit:
                continue
            diff = compare(m_ref.summary, m_cand.summary)
            ratio: float | None = None
            if m_ref.better != Better.INFO and m_ref.value > 0 and m_cand.value > 0:
                ratio = (
                    m_cand.value / m_ref.value
                    if m_ref.better == Better.HIGHER
                    else m_ref.value / m_cand.value
                )
            out.append(
                MetricDelta(
                    r_ref.bench_id,
                    r_ref.domain,
                    m_cand,
                    m_ref,
                    diff.delta_pct,
                    diff.significant,
                    ratio,
                )
            )
    return out, skipped


def domain_index(items: list[MetricDelta]) -> dict[str, tuple[float, int]]:
    by_domain: dict[str, list[float]] = {}
    for d in items:
        if d.ratio is not None:
            by_domain.setdefault(d.domain, []).append(d.ratio)
    return {dom: (geomean(r), len(r)) for dom, r in by_domain.items()}


def _name(record: RunRecord) -> str:
    return record.meta.label or record.meta.run_id


def _delta_text(d: MetricDelta) -> str:
    if math.isnan(d.delta_pct):
        return "—"
    return tr(T(f"compare.verdict.{d.verdict}", delta=d.delta_pct))


def _rows(items: list[MetricDelta]) -> list[list[str]]:
    return [
        [
            d.bench_id,
            tr(d.metric.title),
            metric_value(d.ref),
            metric_value(d.metric),
            _delta_text(d),
        ]
        for d in items
    ]


def to_html(records: list[RunRecord], reg: Registry) -> str:
    ref = records[0]
    parts = [f"<h1>{esc(tr(T('compare.title', ref=_name(ref))))}</h1>"]
    cols = "".join(
        f'<div class="card"><b>{esc(_name(r))}</b><br>'
        + "<br>".join(
            f'<span class="mut small">{esc(k)}</span> {esc(v)}' for k, v in machine_lines(r)
        )
        + "</div>"
        for r in records
    )
    parts.append(f'<div class="grid">{cols}</div>')
    for cand in records[1:]:
        items, skipped = deltas(ref, cand)
        parts.append(f"<h2>{esc(tr(T('compare.versus', cand=_name(cand), ref=_name(ref))))}</h2>")
        parts.append(
            html_table(
                [esc(tr(T(f"compare.col.{c}"))) for c in ("domain", "index", "metrics")],
                [
                    [esc(domain_label(dom)), f"{val:.2f}×", str(n)]
                    for dom, (val, n) in domain_index(items).items()
                ],
                num_cols=(1, 2),
            )
        )
        css = {"better": "better", "worse": "worse"}
        rows = [
            [
                f"<code>{esc(row[0])}</code>",
                esc(row[1]),
                esc(row[2]),
                esc(row[3]),
                f'<span class="{css.get(d.verdict, "mut")}">{esc(row[4])}</span>',
            ]
            for row, d in zip(_rows(items), items, strict=True)
        ]
        parts.append(
            html_table(
                [
                    esc(tr(T("compare.col.benchmark"))),
                    esc(tr(T("compare.col.metric"))),
                    esc(_name(ref)),
                    esc(_name(cand)),
                    "Δ",
                ],
                rows,
                num_cols=(2, 3, 4),
            )
        )
        if skipped:
            parts.append(
                '<p class="small mut">'
                + esc(
                    tr(
                        T(
                            "compare.not_comparable",
                            items=[f"{s.bench_id} ({tr(s.reason)})" for s in skipped],
                        )
                    )
                )
                + "</p>"
            )
    parts.append(f'<p class="small mut">{esc(tr(T("compare.legend")))}</p>')
    return page(tr(T("compare.page_title")), "".join(parts))


def to_markdown(records: list[RunRecord], reg: Registry) -> str:
    ref = records[0]
    out = [f"# {tr(T('compare.title', ref=_name(ref)))}", ""]
    for cand in records[1:]:
        items, skipped = deltas(ref, cand)
        out += [f"## {tr(T('compare.versus', cand=_name(cand), ref=_name(ref)))}", ""]
        out.append(
            md_table(
                [tr(T(f"compare.col.{c}")) for c in ("domain", "index", "metrics")],
                [
                    [domain_label(d), f"{v:.2f}×", str(n)]
                    for d, (v, n) in domain_index(items).items()
                ],
            )
        )
        out += [
            "",
            md_table(
                [
                    tr(T("compare.col.benchmark")),
                    tr(T("compare.col.metric")),
                    _name(ref),
                    _name(cand),
                    "Δ",
                ],
                _rows(items),
            ),
            "",
        ]
        if skipped:
            out += [
                tr(
                    T(
                        "compare.not_comparable",
                        items=[f"{s.bench_id} ({tr(s.reason)})" for s in skipped],
                    )
                ),
                "",
            ]
    out += [tr(T("compare.legend")), ""]
    return "\n".join(out)


def write(records: list[RunRecord], reg: Registry, paths: BenchPaths) -> list[Path]:
    stamp = f"{datetime.now():%Y-%m-%d_%H%M%S}"
    names = "_vs_".join(
        safe_name(_name(r), COMPARISON_NAME_CHARS) for r in records[:COMPARISON_NAMED_RUNS]
    )
    out_dir = paths.results / "_comparisons" / f"{stamp}_{names}"
    out_dir.mkdir(parents=True, exist_ok=True)
    html_path = out_dir / "comparison.html"
    md_path = out_dir / "comparison.md"
    html_path.write_text(to_html(records, reg), encoding="utf-8")
    md_path.write_text(to_markdown(records, reg), encoding="utf-8")
    return [html_path, md_path]
