"""Comparison report: the first run is the reference, every other run is measured against it.

The numbers come from `report/score.py`; here they become a page and a Markdown file.
"""

from __future__ import annotations

import math
from datetime import datetime
from pathlib import Path

from benchsuite.core.i18n import T
from benchsuite.core.paths import BenchPaths, safe_name
from benchsuite.core.registry import Registry
from benchsuite.core.results import RunRecord
from benchsuite.parameters.report import COMPARISON_NAME_CHARS, COMPARISON_NAMED_RUNS
from benchsuite.report.blocks import domain_label, esc, html_table, md_table, metric_value, page, tr
from benchsuite.report.dashboard import Entry, pc_name, run_name, score_chart
from benchsuite.report.render import machine_lines
from benchsuite.report.score import MetricDelta, deltas, scores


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
    parts = [f"<h1>{esc(tr(T('compare.title', ref=run_name(ref))))}</h1>"]
    cols = "".join(
        f'<div class="card"><b>{esc(run_name(r))}</b><br>'
        + "<br>".join(
            f'<span class="mut small">{esc(k)}</span> {esc(v)}' for k, v in machine_lines(r)
        )
        + "</div>"
        for r in records
    )
    parts.append(f'<div class="grid">{cols}</div>')
    chart = score_chart(
        [Entry(f"{run_name(r)} · {pc_name(r)}", scores(ref, r, reg)) for r in records[1:]],
        reg,
        run_name(ref),
    )
    parts.append(f"<h2>{esc(tr(T('dashboard.by_module')))}</h2>{chart}")
    for cand in records[1:]:
        items, skipped = deltas(ref, cand)
        versus = T("compare.versus", cand=run_name(cand), ref=run_name(ref))
        parts.append(f"<h2>{esc(tr(versus))}</h2>")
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
                    esc(run_name(ref)),
                    esc(run_name(cand)),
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
    out = [f"# {tr(T('compare.title', ref=run_name(ref)))}", ""]
    for cand in records[1:]:
        items, skipped = deltas(ref, cand)
        out += [f"## {tr(T('compare.versus', cand=run_name(cand), ref=run_name(ref)))}", ""]
        out.append(
            md_table(
                [tr(T(f"compare.col.{c}")) for c in ("domain", "score")],
                [[domain_label(d), f"{v:.0f}"] for d, v in scores(ref, cand, reg).domains.items()],
            )
        )
        out += [
            "",
            md_table(
                [
                    tr(T("compare.col.benchmark")),
                    tr(T("compare.col.metric")),
                    run_name(ref),
                    run_name(cand),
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
        safe_name(run_name(r), COMPARISON_NAME_CHARS) for r in records[:COMPARISON_NAMED_RUNS]
    )
    out_dir = paths.results / "_comparisons" / f"{stamp}_{names}"
    out_dir.mkdir(parents=True, exist_ok=True)
    html_path = out_dir / "comparison.html"
    md_path = out_dir / "comparison.md"
    html_path.write_text(to_html(records, reg), encoding="utf-8")
    md_path.write_text(to_markdown(records, reg), encoding="utf-8")
    return [html_path, md_path]
