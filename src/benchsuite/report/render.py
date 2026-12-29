"""Single-run report: `report.html` (self-contained) and `report.md` in the run folder, in the
current language (any past run can be re-rendered in another language: `bench report --lang`).

The page reads top-down like a test app: score and this PC, every PC's scores, what to fix,
then one compact card per test, with descriptions, raw facts and tables folded."""

from __future__ import annotations

from collections.abc import Mapping
from pathlib import Path
from typing import Any

from benchsuite.core.conditions import standby_unknown, was_in_standby
from benchsuite.core.i18n import T
from benchsuite.core.model import BenchResult, Metric, Status
from benchsuite.core.registry import Registry
from benchsuite.core.results import RunRecord
from benchsuite.core.scheduling import PowerSaving, Priority, given
from benchsuite.parameters.report import (
    INFO_NOTE_CHARS,
    MAX_INFO_ITEMS,
    MAX_TABLE_COLS,
    MAX_TABLE_ROWS,
    TEST_ROW_METRICS,
)
from benchsuite.report import devices, pcs, uses
from benchsuite.report.blocks import (
    BETTER_ARROW,
    cell,
    chip,
    domain_label,
    esc,
    fold,
    html_table,
    kv_grid,
    label,
    md_table,
    metric_spread,
    metric_value,
    page,
    severity_label,
    sorted_findings,
    spread_short,
    status_label,
    tr,
)
from benchsuite.report.dashboard import (
    entries,
    hero,
    own_scores,
    performance_section,
    score_markdown,
    t,
)
from benchsuite.report.matrix import tone
from benchsuite.report.peers import Peers
from benchsuite.report.problems import guides_markdown, problems
from benchsuite.report.score import REFERENCE_SCORE, MetricDelta, bench_scores, deltas

NO_PEERS = Peers(None)
Ratios = Mapping[tuple[str, str], MetricDelta]
BenchScores = Mapping[tuple[str, str], float]
INTERNAL_INFO = {"summary", "portable", "windows", "hardware", "workload"}  # shown elsewhere
STATUS_CHIP = {Status.OK: "good", Status.FAILED: "crit"}


def run_lines(record: RunRecord) -> list[tuple[str, str]]:
    """The run itself: when, which level, which label."""
    lines = [
        (tr(T("report.host")), record.meta.host),
        (tr(T("report.level")), tr(T(f"level.{record.meta.level}"))),
        (tr(T("report.started")), record.meta.started_at),
        (tr(T("report.finished")), record.meta.finished_at or tr(T("report.interrupted"))),
    ]
    if record.meta.label:
        lines.insert(0, (tr(T("report.label")), record.meta.label))
    return lines


def condition_notes(result: BenchResult) -> list[str]:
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
    if other := sorted({g.program for g in given(c) if g.priority not in (g.asked, None)}):
        notes.append(tr(T("report.priority_not_given", programs=other)))
    saving = (PowerSaving.ON, PowerSaving.SYSTEM)
    if slowed := sorted({g.program for g in given(c) if g.power_saving in saving}):
        notes.append(tr(T("report.power_saving_left", programs=slowed)))
    return notes


def scheduling_line(result: BenchResult) -> str:
    """What the programs of a test ran with, in words; "" when it was not looked at."""
    programs = given(result.conditions)
    if not programs or result.status != Status.OK:
        return ""
    parts = []
    workload = result.info.get("workload")
    if isinstance(workload, dict) and workload.get("rt_priority") is True:  # audio.dsp_rt
        parts.append(T("report.ran_realtime"))
    elif high := sorted({g.program for g in programs if g.priority == g.asked == Priority.HIGH}):
        parts.append(T("report.ran_high", programs=high))
    elif all(g.priority == Priority.NORMAL for g in programs):
        parts.append(T("report.ran_normal"))
    if all(g.power_saving == PowerSaving.OFF for g in programs):
        parts.append(T("report.no_power_saving"))
    unknown = {g.program for g in programs if g.priority is None}
    unknown |= {g.program for g in programs if g.power_saving == PowerSaving.UNKNOWN}
    if unknown:
        parts.append(T("report.scheduling_not_read", programs=sorted(unknown)))
    return " ".join(tr(p) for p in parts)


def scalar_info(info: Mapping[str, Any]) -> tuple[list[tuple[str, str]], list[tuple[str, str]]]:
    """Info values that are not tables: short facts, and long texts (notes, assumptions) that
    read better as a list than inline."""
    items = [
        (label(k), cell(v))
        for k, v in info.items()
        if k not in INTERNAL_INFO and not isinstance(v, dict | list) and cell(v) not in ("", "—")
    ]
    workload = info.get("workload")
    if isinstance(workload, dict) and workload:
        items.insert(0, (tr(T("report.workload")), _workload(workload)))
    items = items[:MAX_INFO_ITEMS]
    facts = [(k, v) for k, v in items if len(v) <= INFO_NOTE_CHARS]
    notes = [(k, v) for k, v in items if len(v) > INFO_NOTE_CHARS]
    return facts, notes


def _workload(workload: Mapping[str, Any]) -> str:
    return ", ".join(f"{label(k)} {cell(v)}" for k, v in workload.items())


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


def _status(r: BenchResult) -> str:
    return status_label(r.status) + (f" — {tr(r.reason)}" if r.reason else "")


def _ratios(record: RunRecord, peers: Peers, reg: Registry) -> Ratios:
    """Score of each metric against the reference; {} without one or for the reference itself."""
    if peers.reference is None or peers.reference.path.resolve() == record.path.resolve():
        return {}
    items, _ = deltas(peers.reference, record, reg)
    return {(d.bench_id, d.metric.key): d for d in items if d.ratio is not None}


def _bench_scores(record: RunRecord, peers: Peers, reg: Registry) -> BenchScores:
    if peers.reference is None or peers.reference.path.resolve() == record.path.resolve():
        return {}
    return bench_scores(deltas(peers.reference, record, reg)[0], reg)


# --- one row per test ---------------------------------------------------------------------------


def _score_cell(ratios: Ratios, bench_id: str, m: Metric) -> list[str]:
    if not ratios:
        return []
    d = ratios.get((bench_id, m.key))
    if d is None or d.ratio is None:
        return ['<span class="mut">—</span>']
    css = {"better": "better", "worse": "worse"}.get(d.verdict, "mut")
    return [f'<span class="{css}">{d.ratio * REFERENCE_SCORE:.0f}</span>']


def _metric_row(r: BenchResult, m: Metric, ratios: Ratios) -> list[str]:
    arrow = BETTER_ARROW[m.better.value]
    name = esc(tr(m.title)) + (f' <span class="mut">{arrow}</span>' if arrow else "")
    note = tr(m.note)
    if note:
        name += f'<br><span class="small mut">{esc(note)}</span>'
    short, full = spread_short(m)
    spread = f'<span title="{esc(full)}">{esc(short)}</span>'
    if m.summary.unstable:
        spread += " " + chip(tr(T("report.unstable")), "warn")
    return [name, esc(metric_value(m)), spread, *_score_cell(ratios, r.bench_id, m)]


def _metrics_table(r: BenchResult, ratios: Ratios) -> str:
    columns = ("metric", "value", "spread", *(("score",) if ratios else ()))
    headers = [t(f"report.col.{c}") for c in columns]
    rows = [_metric_row(r, m, ratios) for m in r.metrics]
    numbers = [i for i, c in enumerate(columns) if c in ("value", "score")]
    return html_table(headers, rows, num_cols=numbers)


def _details(r: BenchResult, what: str, ratios: Ratios) -> str:
    """Everything of a test past its row: metrics, description, raw facts and tables."""
    parts = [_metrics_table(r, ratios)] if r.metrics else []
    parts.append(
        f'<p class="small mut">{esc(what)} <code>{esc(r.bench_id)}</code> · {r.duration_s:.0f} s</p>'
    )
    if line := scheduling_line(r):
        parts.append(f'<p class="small mut">{esc(line)}</p>')
    if r.status == Status.OK:
        facts, notes = scalar_info(r.info)
        if facts:
            parts.append(kv_grid(facts))
        if notes:
            items = "".join(f"<li><b>{esc(k)}</b>: {esc(v)}</li>" for k, v in notes)
            parts.append(f'<ul class="notes small">{items}</ul>')
        for name, columns, rows, total in info_tables(r.info):
            shown = tr(T("report.rows_shown", shown=len(rows), total=total))
            body = html_table([esc(c) for c in columns], [[esc(c) for c in row] for row in rows])
            parts.append(fold(f'{esc(name)} <span class="mut">({esc(shown)})</span>', body))
    return "".join(parts)


def _score_badge(value: float | None, why: str = "") -> str:
    """A score on a tint; `why` (plain text) says why there is none."""
    if value is None:
        return f'<span class="score-badge na" title="{esc(why)}">—</span>'
    css, arrow = tone(value)
    return f'<span class="score-badge {css}">{value:.0f}<i aria-hidden="true">{arrow}</i></span>'


def _test_row(
    r: BenchResult, reg: Registry, ratios: Ratios, scores: BenchScores, why: Mapping[str, str]
) -> str:
    """A test on one line (name, headline values, score); opened, all the rest."""
    bench = next((b for b in reg.benchmarks if b.id == r.bench_id), None)
    title = tr(bench.title) if bench else r.bench_id
    values = "".join(
        f'<span class="kvi" title="{esc(tr(m.title))}"><small>{esc(tr(m.title))}</small>'
        f"<b>{esc(metric_value(m))}</b></span>"
        for m in r.metrics[:TEST_ROW_METRICS]
    )
    chips = [chip(n, "warn") for n in condition_notes(r)]
    if r.status != Status.OK:
        kind = STATUS_CHIP.get(r.status, "mut")
        chips.insert(0, chip(status_label(r.status), kind, tr(r.reason)))
    reason = why.get(r.bench_id) or tr(T("report.no_test_score"))
    score = _score_badge(scores.get((r.domain, r.bench_id)), reason) if scores else ""
    summary = (
        f'<span class="t-name">{esc(title)}<span class="chips">{"".join(chips)}</span></span>'
        f'<span class="t-vals">{values}</span>{score}'
    )
    body = _details(r, tr(bench.what) if bench else "", ratios)
    return (
        f'<details class="test" id="b-{esc(r.bench_id)}"><summary>{summary}</summary>'
        f"<div>{body}</div></details>"
    )


# --- page --------------------------------------------------------------------------------------------


def to_html(record: RunRecord, reg: Registry, peers: Peers = NO_PEERS, cmd: str = "bench") -> str:
    items = entries(record, peers, reg)
    domains = [d for d in reg.domains if any(r.domain == d.id for r in record.results)]
    ratios = _ratios(record, peers, reg)
    use_cards = uses.section(record)
    links = [("uses", t("uses.heading"))] if use_cards else []
    links += [("scores", t("dashboard.by_module")), ("problems", t("dashboard.to_fix"))]
    links += [(d.id, esc(tr(d.title))) for d in domains]
    meta = [
        pcs.summary(record).cpu or record.meta.host,
        tr(T(f"level.{record.meta.level}")),
        record.meta.started_at[:16].replace("T", " "),
        f"bench-suite {record.meta.tool_version}",
    ]
    name = record.meta.label or record.meta.host
    parts = [
        f'<header class="top"><h1>{esc(tr(T("report.title", name=name)))}</h1>'
        f'<p class="mut">{esc(" · ".join(meta))}</p></header>',
        hero(record, peers, own_scores(record, peers, reg)),
        '<nav class="toc">' + "".join(f'<a href="#{i}">{n}</a>' for i, n in links) + "</nav>",
        use_cards,
        performance_section(record, peers, reg, items),
        devices.section(record),
        f'<h2 id="problems">{t("dashboard.to_fix")}</h2>',
        problems(record, cmd),
    ]
    tests = _bench_scores(record, peers, reg)
    module = own_scores(record, peers, reg)
    why = {n.bench_id: tr(n.reason) for n in (module.not_comparable if module else ())}
    for dom in domains:
        rows = "".join(
            _test_row(r, reg, ratios, tests, why) for r in record.results if r.domain == dom.id
        )
        value = module.domains.get(dom.id) if module is not None else None
        badge = _score_badge(value) if value is not None else ""
        parts.append(
            f'<section id="{dom.id}"><h2>{esc(tr(dom.title))} {badge}</h2>'
            f'<p class="mut small">{esc(tr(dom.summary))}</p><div class="card tests">{rows}</div>'
            "</section>"
        )
    parts.append(f'<footer class="small mut">{t("report.legend")}</footer>')
    return page(f"bench-suite {record.meta.run_id}", "".join(parts))


def _metric_rows_md(result: BenchResult) -> list[list[str]]:
    return [
        [tr(m.title), metric_value(m), metric_spread(m), BETTER_ARROW[m.better.value], tr(m.note)]
        for m in result.metrics
    ]


def _findings_md(record: RunRecord) -> list[str]:
    findings = sorted_findings(record.findings)
    if not findings:
        return [tr(T("report.no_findings"))]
    headers = [tr(T(f"report.col.{c}")) for c in ("severity", "area", "finding", "todo")]
    rows = [
        [
            severity_label(f.severity),
            domain_label(f.area),
            tr(f.message) + (f" ({tr(f.evidence)})" if f.evidence else ""),
            tr(f.recommendation),
        ]
        for f in findings
    ]
    return [md_table(headers, rows)]


def _bench_md(r: BenchResult, reg: Registry) -> list[str]:
    bench = next((b for b in reg.benchmarks if b.id == r.bench_id), None)
    title = tr(bench.title) if bench else r.bench_id
    out = [f"### {title} (`{r.bench_id}`) — {_status(r)}", ""]
    notes = condition_notes(r)
    if notes:
        out += [f"> {tr(T('report.conditions', notes='; '.join(notes)))}", ""]
    if r.metrics:
        columns = ("metric", "value", "spread", "direction", "notes")
        headers = [tr(T(f"report.col.{c}")) for c in columns]
        out += [md_table(headers, _metric_rows_md(r)), ""]
    if line := scheduling_line(r):
        out += [line, ""]
    if r.status != Status.OK:
        return out
    facts, long = scalar_info(r.info)
    out += [f"- {k}: {v}" for k, v in (*facts, *long)]
    if facts or long:
        out.append("")
    for name, headers, rows, total in info_tables(r.info):
        shown = tr(T("report.rows_shown", shown=len(rows), total=total))
        out += [f"**{name}** ({shown})", "", md_table(headers, rows), ""]
    return out


def to_markdown(
    record: RunRecord, reg: Registry, peers: Peers = NO_PEERS, cmd: str = "bench"
) -> str:
    summary = pcs.summary(record)
    out = [f"# {tr(T('report.title', name=record.meta.label or record.meta.host))}", ""]
    out += [f"- **{k}**: {v}" for k, v in (*pcs.hardware(summary), *run_lines(record))]
    out += ["", pcs.markdown([(summary, own_scores(record, peers, reg))])]
    out += uses.markdown([(record.meta.label or record.meta.host, record)])
    if any(r.metrics for r in record.results):
        out += score_markdown(record, peers, reg)
    out += devices.markdown(record)
    out += ["", f"## {tr(T('report.findings'))}", "", *_findings_md(record)]
    guides = guides_markdown(record, cmd)
    if guides:
        out += ["", f"## {tr(T('dashboard.guides'))}", *guides]
    for dom in reg.domains:
        results = [r for r in record.results if r.domain == dom.id]
        if results:
            out += ["", f"## {tr(dom.title)}", ""]
            for r in results:
                out += _bench_md(r, reg)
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
