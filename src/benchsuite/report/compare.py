"""Comparison of several PCs (or runs) as a dashboard: who each PC is, its scores, what could not
be compared and why, and for each PC its biggest differences, with the full tables folded.

The first run is the reference (100); the numbers come from `report/score.py`.
"""

from __future__ import annotations

import math
from collections.abc import Sequence
from datetime import datetime
from pathlib import Path

from benchsuite.core.i18n import T, Text
from benchsuite.core.paths import BenchPaths, safe_name
from benchsuite.core.registry import Registry
from benchsuite.core.results import RunRecord
from benchsuite.parameters.report import (
    COMPARE_TOP_DELTAS,
    COMPARISON_NAME_CHARS,
    COMPARISON_NAMED_RUNS,
)
from benchsuite.report import pcs, state, uses
from benchsuite.report.blocks import chip, esc, fold, html_table, md_table, metric_value, page, tr
from benchsuite.report.dashboard import entry_note, run_names, t, why_not_scored
from benchsuite.report.matrix import (
    Entry,
    legend,
    matrix_markdown,
    measured,
    ranking,
    score_matrix,
)
from benchsuite.report.score import MetricDelta, NotComparable, Scores, common_scores, deltas

VERDICT_CSS = {"better": "better", "worse": "worse"}


def _delta_text(d: MetricDelta) -> str:
    if math.isnan(d.delta_pct):
        return tr(T(f"compare.from_zero.{d.verdict}"))
    return tr(T(f"compare.verdict.{d.verdict}", delta=d.delta_pct))


def _bench_title(reg: Registry, bench_id: str) -> str:
    bench = next((b for b in reg.benchmarks if b.id == bench_id), None)
    return tr(bench.title) if bench else bench_id


def gaps(
    ref: RunRecord, cand: RunRecord, skipped: Sequence[NotComparable]
) -> list[tuple[str, str]]:
    """Every test of the two runs that is not compared, with the reason: a different device,
    workload or conditions (`skipped`, from `deltas`), or measured on one of the two PCs only,
    the whole test or some of its metrics (another drive, an encoder one GPU does not have)."""
    out = [(s.bench_id, tr(s.reason)) for s in skipped]
    measured = {r.bench_id for r in ref.results if r.metrics}
    theirs = {r.bench_id for r in cand.results if r.metrics}
    out += [(b, tr(T("compare.only_on", pc=ref.meta.host))) for b in sorted(measured - theirs)]
    out += [(b, tr(T("compare.only_on", pc=cand.meta.host))) for b in sorted(theirs - measured)]
    for r in ref.results:
        other = cand.result(r.bench_id)
        if other is None or not r.metrics or not other.metrics or r.bench_id in dict(out):
            continue
        for mine, theirs_, pc in ((r, other, ref), (other, r, cand)):
            keys = {(m.key, m.unit) for m in theirs_.metrics}
            alone = [m for m in mine.metrics if (m.key, m.unit) not in keys]
            if alone:
                what = tr(T("compare.some_metrics", bench=r.bench_id, count=len(alone)))
                out.append((what, tr(T("compare.only_on", pc=pc.meta.host))))
    return out


def _by_reason(items: Sequence[tuple[str, str]]) -> dict[str, list[str]]:
    grouped: dict[str, list[str]] = {}
    for bench_id, reason in items:
        grouped.setdefault(reason, []).append(bench_id)
    return grouped


def _top(items: Sequence[MetricDelta]) -> tuple[list[MetricDelta], list[MetricDelta]]:
    """The biggest real differences: the most worse and the most better, by score ratio. From 0
    to 500 misses has no ratio and is as big as a change can be."""

    def size(d: MetricDelta) -> float:
        return d.ratio or (0.0 if d.verdict == "worse" else math.inf)

    real = sorted((d for d in items if d.verdict in VERDICT_CSS), key=size)
    worse = [d for d in real if d.verdict == "worse"][:COMPARE_TOP_DELTAS]
    better = [d for d in reversed(real) if d.verdict == "better"][:COMPARE_TOP_DELTAS]
    return worse, better


def _delta_line(d: MetricDelta, reg: Registry) -> str:
    css = VERDICT_CSS.get(d.verdict, "mut")
    return (
        f'<li><span class="d-what">{esc(tr(d.metric.title))}</span>'
        f'<span class="small mut">{esc(_bench_title(reg, d.bench_id))}</span>'
        f'<span class="d-val">{esc(metric_value(d.ref))} → <b>{esc(metric_value(d.metric))}</b> '
        f'<span class="pill {css}">{esc(_delta_text(d))}</span></span></li>'
    )


def _rows(items: Sequence[MetricDelta], reg: Registry, html: bool) -> list[list[str]]:
    rows = []
    for d in items:
        cells = [
            _bench_title(reg, d.bench_id),
            tr(d.metric.title),
            metric_value(d.ref),
            metric_value(d.metric),
            _delta_text(d),
        ]
        if html:
            cells = [esc(c) for c in cells]
            cells[-1] = f'<span class="{VERDICT_CSS.get(d.verdict, "mut")}">{cells[-1]}</span>'
        rows.append(cells)
    return rows


def _headers(ref: str, cand: str) -> list[str]:
    return [tr(T("compare.col.benchmark")), tr(T("compare.col.metric")), ref, cand, "Δ"]


def _versus_card(ref: RunRecord, cand: RunRecord, names: dict[Path, str], reg: Registry) -> str:
    items, skipped = deltas(ref, cand, reg)
    counts = {v: sum(1 for d in items if d.verdict == v) for v in ("better", "worse", "same")}
    chips = (
        chip(tr(T("compare.count.better", count=counts["better"])), "up")
        + chip(tr(T("compare.count.worse", count=counts["worse"])), "down")
        + chip(tr(T("compare.count.same", count=counts["same"])))
    )
    worse, better = _top(items)
    lists = ""
    for title, chosen in ((t("compare.most_worse"), worse), (t("compare.most_better"), better)):
        if chosen:
            lines = "".join(_delta_line(d, reg) for d in chosen)
            lists += f'<div><h4>{title}</h4><ul class="deltas">{lines}</ul></div>'
    gone = _by_reason(gaps(ref, cand, skipped))
    gap = "".join(
        f'<li>{esc(reason)}<div class="chips">{"".join(chip(i) for i in ids)}</div></li>'
        for reason, ids in gone.items()
    )
    gap_html = (
        f'<div class="gaps"><h4>{t("compare.not_compared")}</h4><ul class="small">{gap}</ul></div>'
        if gap
        else ""
    )
    table = html_table(
        [esc(h) for h in _headers(names[ref.path], names[cand.path])],
        _rows(items, reg, html=True),
        num_cols=(2, 3, 4),
    )
    full = fold(t("compare.all_metrics", count=len(items)), table) if items else ""
    title = t("compare.versus", cand=names[cand.path], ref=names[ref.path])
    warnings = state.notes_html(state.notes(ref, cand))
    return (
        f'<div class="card versus"><header class="bench-head"><h3>{title}</h3>'
        f'<div class="chips">{chips}</div></header>{warnings}<div class="cols">{lists}</div>'
        f"{gap_html}{full}</div>"
    )


def _named(records: list[RunRecord], names: dict[Path, str]) -> list[tuple[str, RunRecord]]:
    return [(f"{r.meta.host} ({names[r.path]})", r) for r in records]


def _cards(records: list[RunRecord], all_scores: list[Scores]) -> str:
    cards = []
    for i, (record, sc) in enumerate(zip(records, all_scores, strict=True)):
        badges = [chip(tr(T("matrix.reference")), "ref")] if i == 0 else []
        top = pcs.score_block(sc, tr(why_not_scored(sc)))
        cards.append(pcs.card(pcs.summary(record), top, badges, f"pc-{i}"))
    return f'<div class="pcs">{"".join(cards)}</div>'


def _not_shared(all_scores: Sequence[Scores]) -> list[Text]:
    """The tests out of the overall score because not every PC has them (the same for all)."""
    benches = all_scores[0].not_shared
    return [T("compare.not_shared", benches=list(benches))] if benches else []


def _entries(records: list[RunRecord], all_scores: list[Scores]) -> list[Entry]:
    return [
        Entry(r.meta.host, entry_note(r), sc, "ref" if i == 0 else "", f"pc-{i}", measured(r))
        for i, (r, sc) in enumerate(zip(records, all_scores, strict=True))
    ]


def to_html(records: list[RunRecord], reg: Registry) -> str:
    ref = records[0]
    names = {r.path: n for r, n in zip(records, run_names(records), strict=True)}
    all_scores = common_scores(ref, records, reg)
    levels = ", ".join(dict.fromkeys(tr(T(f"level.{r.meta.level}")) for r in records))
    sub = t("compare.subtitle", ref=f"{ref.meta.host} ({names[ref.path]})", levels=levels)
    parts = [
        f'<header class="top"><h1>{t("compare.title_n", count=len(records))}</h1>'
        f'<p class="mut">{sub}</p></header>',
        f'<h2 id="pcs">{t("compare.who")}</h2>{_cards(records, all_scores)}',
        uses.table(_named(records, names)),
        f'<h2 id="scores">{t("dashboard.by_module")}</h2>',
        ranking(_entries(records, all_scores)),
        score_matrix(_entries(records, all_scores), reg),
        f'<p class="small mut">{esc(tr(legend()))}</p>',
        *(f'<p class="small mut">{esc(tr(n))}</p>' for n in _not_shared(all_scores)),
        f'<h2 id="details">{t("compare.differences")}</h2>',
        *(_versus_card(ref, cand, names, reg) for cand in records[1:]),
        f'<footer class="small mut">{t("compare.legend")}</footer>',
    ]
    return page(tr(T("compare.page_title")), "".join(parts))


def to_markdown(records: list[RunRecord], reg: Registry) -> str:
    ref = records[0]
    names = {r.path: n for r, n in zip(records, run_names(records), strict=True)}
    all_scores = common_scores(ref, records, reg)
    out = [f"# {tr(T('compare.title_n', count=len(records)))}", ""]
    out += [pcs.markdown([(pcs.summary(r), sc) for r, sc in zip(records, all_scores, strict=True)])]
    out += uses.markdown(_named(records, names))
    out += ["", f"## {tr(T('dashboard.by_module'))}", ""]
    out += [matrix_markdown(_entries(records, all_scores), reg), "", tr(legend()), ""]
    out += [f"{tr(n)}\n" for n in _not_shared(all_scores)]
    for cand in records[1:]:
        items, skipped = deltas(ref, cand, reg)
        out += [f"## {tr(T('compare.versus', cand=names[cand.path], ref=names[ref.path]))}", ""]
        out += [f"> {tr(n)}\n" for n in state.notes(ref, cand)]
        if items:
            headers = _headers(names[ref.path], names[cand.path])
            out += [md_table(headers, _rows(items, reg, html=False)), ""]
        gone = _by_reason(gaps(ref, cand, skipped))
        if gone:
            out += [tr(T("compare.not_compared")), ""]
            out += [f"- {reason}: {', '.join(ids)}" for reason, ids in gone.items()]
            out.append("")
    out += [tr(T("compare.legend")), ""]
    return "\n".join(out)


def write(records: list[RunRecord], reg: Registry, paths: BenchPaths) -> list[Path]:
    stamp = f"{datetime.now():%Y-%m-%d_%H%M%S}"
    names = "_vs_".join(
        safe_name(n, COMPARISON_NAME_CHARS) for n in run_names(records)[:COMPARISON_NAMED_RUNS]
    )
    out_dir = paths.results / "_comparisons" / f"{stamp}_{names}"
    out_dir.mkdir(parents=True, exist_ok=True)
    html_path = out_dir / "comparison.html"
    md_path = out_dir / "comparison.md"
    html_path.write_text(to_html(records, reg), encoding="utf-8")
    md_path.write_text(to_markdown(records, reg), encoding="utf-8")
    return [html_path, md_path]
