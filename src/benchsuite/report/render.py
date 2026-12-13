"""Single-run report: `report.html` (self-contained) and `report.md` in the run folder, in the
current language (any past run can be re-rendered in another language: `bench report --lang`)."""

from __future__ import annotations

from collections.abc import Mapping
from pathlib import Path
from typing import Any

from benchsuite.core.i18n import T, render
from benchsuite.core.model import BenchResult, Status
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


def _findings_html(record: RunRecord) -> str:
    findings = sorted_findings(record.findings)
    if not findings:
        return f'<p class="mut">{esc(tr(T("report.no_findings")))}</p>'
    headers = [tr(T(f"report.col.{c}")) for c in ("severity", "area", "finding", "todo", "source")]
    return html_table(
        [esc(h) for h in headers],
        [
            [
                f'<span class="sev-{f.severity.value}">{esc(severity_label(f.severity))}</span>',
                esc(domain_label(f.area)),
                esc(tr(f.message))
                + (
                    f'<br><span class="mut small">{esc(tr(f.evidence))}</span>'
                    if f.evidence
                    else ""
                ),
                esc(tr(f.recommendation)),
                f'<span class="small mut">{esc(tr(f.source))}</span>',
            ]
            for f in findings
        ],
    )


def _result_html(r: BenchResult, reg: Registry) -> list[str]:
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
        parts.append(
            f'<p class="small sev-warning">{esc(tr(T("report.conditions", notes=note)))}</p>'
        )
    if r.metrics:
        parts.append(
            html_table(
                [esc(h) for h in _metric_headers()],
                [[esc(c) for c in row] for row in _metric_rows(r)],
                num_cols=(1,),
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
        for name, headers, rows, total in info_tables(r.info):
            shown = tr(T("report.rows_shown", shown=len(rows), total=total))
            parts.append(
                f"<details><summary>{esc(name)} ({esc(shown)})</summary>"
                + html_table([esc(h) for h in headers], [[esc(c) for c in row] for row in rows])
                + "</details>"
            )
    return parts


def to_html(record: RunRecord, reg: Registry) -> str:
    parts = [
        f"<h1>{esc(tr(T('report.title', name=record.meta.label or record.meta.host)))}</h1>",
        f'<p class="mut">run <code>{esc(record.meta.run_id)}</code> · '
        f"bench-suite {esc(record.meta.tool_version)}</p>",
        '<div class="card grid">'
        + "".join(
            f'<div><span class="mut small">{esc(k)}</span><br>{esc(v)}</div>'
            for k, v in machine_lines(record)
        )
        + "</div>",
        f"<h2>{esc(tr(T('report.findings')))}</h2>",
        _findings_html(record),
    ]
    for dom in reg.domains:
        results = [r for r in record.results if r.domain == dom.id]
        if not results:
            continue
        parts.append(f'<h2>{esc(tr(dom.title))}</h2><p class="mut">{esc(tr(dom.summary))}</p>')
        for r in results:
            parts += _result_html(r, reg)
    parts.append(f'<p class="small mut">{esc(tr(T("report.legend")))}</p>')
    return page(f"bench-suite {record.meta.run_id}", "".join(parts))


def to_markdown(record: RunRecord, reg: Registry) -> str:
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


def write(record: RunRecord, reg: Registry) -> list[Path]:
    html_path = record.path / "report.html"
    md_path = record.path / "report.md"
    html_path.write_text(to_html(record, reg), encoding="utf-8")
    md_path.write_text(to_markdown(record, reg), encoding="utf-8")
    return [html_path, md_path]
