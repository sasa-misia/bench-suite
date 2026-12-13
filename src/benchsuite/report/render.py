"""Single-run report: `report.html` (self-contained) and `report.md` in the run folder, in the
current language (any past run can be re-rendered in another language: `bench report --lang`)."""

from __future__ import annotations

from collections.abc import Mapping
from pathlib import Path
from typing import Any

from benchsuite.core.conditions import standby_unknown, was_in_standby
from benchsuite.core.i18n import T, render
from benchsuite.core.model import BenchResult, Metric, Status
from benchsuite.core.registry import Registry
from benchsuite.core.results import RunRecord
from benchsuite.parameters.report import MAX_INFO_ITEMS, MAX_TABLE_COLS, MAX_TABLE_ROWS
from benchsuite.report.blocks import (
    BETTER_ARROW,
    cell,
    domain_label,
    esc,
    html_table,
    label,
    md_table,
    metric_spread,
    metric_value,
    page,
    severity_label,
    sorted_findings,
    status_label,
    tr,
)
from benchsuite.report.dashboard import (
    entries,
    guides_markdown,
    hero,
    pc_name,
    performance_section,
    problems,
    score_markdown,
    standby_markdown,
)
from benchsuite.report.peers import Peers
from benchsuite.report.score import REFERENCE_SCORE, MetricDelta, deltas

NO_PEERS = Peers(None)
Ratios = Mapping[tuple[str, str], MetricDelta]
INTERNAL_INFO = {"summary", "portable", "windows", "hardware", "workload"}  # shown elsewhere


def machine_lines(record: RunRecord) -> list[tuple[str, str]]:
    summary: Mapping[str, Any] = record.machine.get("summary") or {}
    ram = (
        render(T("report.ram_line", gb=summary.get("ram_gb") or 0))
        if summary.get("ram_gb")
        else "—"
    )
    if summary.get("ram_modules"):
        ram += render(T("report.ram_modules", count=summary["ram_modules"]))
    if summary.get("ram_mts"):
        ram += f" @ {'/'.join(str(s) for s in summary['ram_mts'])} MT/s"
    lines = [
        (tr(T("report.computer")), summary.get("computer") or "—"),
        ("CPU", summary.get("cpu") or "—"),
        ("GPU", ", ".join(summary.get("gpus") or []) or "—"),
        ("RAM", ram),
        (tr(T("report.os")), f"{summary.get('os') or '—'} {summary.get('os_build') or ''}".strip()),
        (tr(T("report.host")), record.meta.host),
        (tr(T("report.level")), tr(T(f"level.{record.meta.level}"))),
        (tr(T("report.started")), record.meta.started_at),
        (tr(T("report.finished")), record.meta.finished_at or tr(T("report.interrupted"))),
    ]
    if record.meta.label:
        lines.insert(0, (tr(T("report.label")), record.meta.label))
    return lines


def condition_notes(result: BenchResult) -> str:
    c = result.conditions
    notes = []
    if c.get("quiet") is False:
        notes.append(tr(T("report.busy", cpu=c.get("background_cpu_pct") or 0)))
    if was_in_standby(c):
        notes.append(tr(T("report.standby", seconds=c["standby_s"])))
    if standby_unknown(c):
        notes.append(tr(T("report.standby_unknown")))
    if c.get("on_battery"):
        notes.append(tr(T("report.on_battery")))
    return "; ".join(notes)


def scalar_info(info: Mapping[str, Any]) -> list[tuple[str, str]]:
    items = [
        (label(k), cell(v))
        for k, v in info.items()
        if k not in INTERNAL_INFO and not isinstance(v, dict | list) and cell(v) not in ("", "—")
    ]
    workload = info.get("workload")
    if isinstance(workload, dict) and workload:
        items.insert(
            0,
            (
                tr(T("report.workload")),
                ", ".join(f"{label(k)} {cell(v)}" for k, v in workload.items()),
            ),
        )
    return items[:MAX_INFO_ITEMS]


def info_tables(info: Mapping[str, Any]) -> list[tuple[str, list[str], list[list[str]], int]]:
    """Info entries that are lists of flat records become tables: (name, headers, rows, total).

    Convention for benchmarks: put a list of dicts in `info` to show it as a table, already
    sorted by relevance (biggest consumers first).
    """
    tables = []
    for key, value in info.items():
        if not (isinstance(value, list) and value and all(isinstance(v, dict) for v in value)):
            continue
        columns: list[str] = []
        for row in value:
            for col in row:
                if col not in columns and not isinstance(row[col], dict):
                    columns.append(col)
        columns = columns[:MAX_TABLE_COLS]
        rows = [[cell(row.get(c)) for c in columns] for row in value[:MAX_TABLE_ROWS]]
        tables.append((label(key), [label(c) for c in columns], rows, len(value)))
    return tables


def _metric_rows(result: BenchResult) -> list[list[str]]:
    return [
        [tr(m.title), metric_value(m), metric_spread(m), BETTER_ARROW[m.better.value], tr(m.note)]
        for m in result.metrics
    ]


def _metric_headers() -> list[str]:
    return [tr(T(f"report.col.{c}")) for c in ("metric", "value", "spread", "direction", "notes")]


def _status(r: BenchResult) -> str:
    return status_label(r.status) + (f" — {tr(r.reason)}" if r.reason else "")


def _ratios(record: RunRecord, peers: Peers) -> Ratios:
    """Score of each metric against the reference; {} without one or for the reference itself."""
    if peers.reference is None or peers.reference.path.resolve() == record.path.resolve():
        return {}
    items, _ = deltas(peers.reference, record)
    return {(d.bench_id, d.metric.key): d for d in items if d.ratio is not None}


def _score_header(ratios: Ratios) -> list[str]:
    return [esc(tr(T("report.col.score")))] if ratios else []


def _score_cell(ratios: Ratios, bench_id: str, m: Metric) -> list[str]:
    if not ratios:
        return []
    d = ratios.get((bench_id, m.key))
    if d is None or d.ratio is None:
        return ["—"]
    css = {"better": "better", "worse": "worse"}.get(d.verdict, "mut")
    return [f'<span class="{css}">{d.ratio * REFERENCE_SCORE:.0f}</span>']


def _result_html(r: BenchResult, reg: Registry, ratios: Ratios) -> list[str]:
    bench = next((b for b in reg.benchmarks if b.id == r.bench_id), None)
    title = tr(bench.title) if bench else r.bench_id
    status = f'<span class="st-{r.status.value}">{esc(_status(r))}</span>'
    parts = [
        f'<h3>{esc(title)} <span class="mut small"><code>{esc(r.bench_id)}'
        f"</code> · {status} · {r.duration_s:.0f}s</span></h3>"
    ]
    if bench is not None:
        parts.append(f'<p class="small mut">{esc(tr(bench.what))}</p>')
    note = condition_notes(r)
    if note:
        parts.append(f'<p class="small">{esc(tr(T("report.conditions", notes=note)))}</p>')
    if r.metrics:
        headers = [esc(h) for h in _metric_headers()]
        parts.append(
            html_table(
                [*headers, *_score_header(ratios)],
                [
                    [*(esc(c) for c in row), *_score_cell(ratios, r.bench_id, m)]
                    for row, m in zip(_metric_rows(r), r.metrics, strict=True)
                ],
                num_cols=(1, len(headers)),  # value and score
            )
        )
    if r.status == Status.OK:
        info = scalar_info(r.info)
        if info:
            parts.append(
                '<p class="small mut">'
                + " · ".join(f"{esc(k)}: {esc(v)}" for k, v in info)
                + "</p>"
            )
        for name, columns, rows, total in info_tables(r.info):
            shown = tr(T("report.rows_shown", shown=len(rows), total=total))
            parts.append(
                f"<details><summary>{esc(name)} ({esc(shown)})</summary>"
                + html_table([esc(c) for c in columns], [[esc(c) for c in row] for row in rows])
                + "</details>"
            )
    return parts


def _machine_card(record: RunRecord) -> str:
    return (
        '<div class="card grid">'
        + "".join(
            f'<div><span class="mut small">{esc(k)}</span><br>{esc(v)}</div>'
            for k, v in machine_lines(record)
        )
        + "</div>"
    )


def to_html(record: RunRecord, reg: Registry, peers: Peers = NO_PEERS, cmd: str = "bench") -> str:
    items = entries(record, peers, reg)
    domains = [d for d in reg.domains if any(r.domain == d.id for r in record.results)]
    ratios = _ratios(record, peers)
    links = [("problems", tr(T("dashboard.to_fix"))), *((d.id, tr(d.title)) for d in domains)]
    parts = [
        f"<header><h1>{esc(tr(T('report.title', name=record.meta.label or record.meta.host)))}</h1>"
        f'<p class="mut">{esc(pc_name(record))} · {esc(tr(T(f"level.{record.meta.level}")))} · '
        f"{esc(record.meta.started_at[:16].replace('T', ' '))} · "
        f"bench-suite {esc(record.meta.tool_version)}</p></header>",
        hero(record, peers, items[0].scores if items else None),
        "<nav>" + "".join(f'<a href="#{i}">{esc(name)}</a>' for i, name in links) + "</nav>",
        performance_section(record, peers, reg, items),
        f'<h2 id="problems">{esc(tr(T("dashboard.to_fix")))}</h2>',
        problems(record, cmd),
        f"<h2>{esc(tr(T('dashboard.this_pc')))}</h2>{_machine_card(record)}",
    ]
    for dom in domains:
        parts.append(
            f'<h2 id="{dom.id}">{esc(tr(dom.title))}</h2><div class="card">'
            f'<p class="mut">{esc(tr(dom.summary))}</p>'
        )
        for r in record.results:
            if r.domain == dom.id:
                parts += _result_html(r, reg, ratios)
        parts.append("</div>")
    parts.append(f'<p class="small mut">{esc(tr(T("report.legend")))}</p>')
    return page(f"bench-suite {record.meta.run_id}", "".join(parts))


def to_markdown(
    record: RunRecord, reg: Registry, peers: Peers = NO_PEERS, cmd: str = "bench"
) -> str:
    out = [f"# {tr(T('report.title', name=record.meta.label or record.meta.host))}", ""]
    out += [f"- **{k}**: {v}" for k, v in machine_lines(record)]
    out += ["", f"## {tr(T('report.findings'))}", ""]
    findings = sorted_findings(record.findings)
    if findings:
        headers = [tr(T(f"report.col.{c}")) for c in ("severity", "area", "finding", "todo")]
        out.append(
            md_table(
                headers,
                [
                    [
                        severity_label(f.severity),
                        domain_label(f.area),
                        tr(f.message) + (f" ({tr(f.evidence)})" if f.evidence else ""),
                        tr(f.recommendation),
                    ]
                    for f in findings
                ],
            )
        )
    else:
        out.append(tr(T("report.no_findings")))
    items = entries(record, peers, reg)
    if any(r.metrics for r in record.results):
        out[1:1] = score_markdown(record, peers, items)
    guides = [*standby_markdown(record, cmd), *guides_markdown(record, cmd)]
    if guides:
        out += ["", f"## {tr(T('dashboard.guides'))}", *guides]
    for dom in reg.domains:
        results = [r for r in record.results if r.domain == dom.id]
        if not results:
            continue
        out += ["", f"## {tr(dom.title)}", ""]
        for r in results:
            bench = next((b for b in reg.benchmarks if b.id == r.bench_id), None)
            title = tr(bench.title) if bench else r.bench_id
            out += [f"### {title} (`{r.bench_id}`) — {_status(r)}", ""]
            note = condition_notes(r)
            if note:
                out += [f"> {tr(T('report.conditions', notes=note))}", ""]
            if r.metrics:
                out += [md_table(_metric_headers(), _metric_rows(r)), ""]
            if r.status != Status.OK:
                continue
            info = scalar_info(r.info)
            if info:
                out += [" · ".join(f"{k}: {v}" for k, v in info), ""]
            for name, headers, rows, total in info_tables(r.info):
                shown = tr(T("report.rows_shown", shown=len(rows), total=total))
                out += [f"**{name}** ({shown})", "", md_table(headers, rows), ""]
    return "\n".join(out) + "\n"


def write(
    record: RunRecord, reg: Registry, peers: Peers = NO_PEERS, cmd: str = "bench"
) -> list[Path]:
    """`cmd`: how the user starts the suite, for the commands shown in the guides."""
    html_path = record.path / "report.html"
    md_path = record.path / "report.md"
    html_path.write_text(to_html(record, reg, peers, cmd), encoding="utf-8")
    md_path.write_text(to_markdown(record, reg, peers, cmd), encoding="utf-8")
    return [html_path, md_path]
