"""The top of the HTML report: scores, state of the PC and what to fix, readable at a glance.

Plain HTML and CSS, no scripts: the file opens anywhere, also offline and from a USB drive.
"""

from __future__ import annotations

import re
from collections.abc import Sequence
from dataclasses import dataclass

from benchsuite.core.conditions import was_in_standby
from benchsuite.core.i18n import T, Text
from benchsuite.core.model import Finding, Severity, Status
from benchsuite.core.registry import DomainKind, Registry
from benchsuite.core.results import RunRecord
from benchsuite.parameters.report import CHART_BAR_PCT, CHART_MIN_SCALE, DASHBOARD_MAX_PCS
from benchsuite.report.blocks import (
    SEVERITY_ORDER,
    domain_label,
    esc,
    html_table,
    md_table,
    severity_icon,
    sorted_findings,
    tr,
)
from benchsuite.report.guides import Applied, applied
from benchsuite.report.peers import Peers
from benchsuite.report.score import REFERENCE_SCORE, Scores, scores


@dataclass(frozen=True)
class Entry:
    """One PC (or run) of the score chart."""

    name: str
    scores: Scores


def t(key: str, **params: object) -> str:
    return esc(tr(T(key, **params)))


def run_name(record: RunRecord) -> str:
    return record.meta.label or record.meta.run_id


def run_names(records: list[RunRecord]) -> list[str]:
    """One name per run, never twice the same: the label, then the PC when labels repeat
    ("before" on three PCs), then the run id when the PC repeats too."""
    names = [run_name(r) for r in records]
    if len(set(names)) < len(names):
        names = [f"{n} · {r.meta.host}" for n, r in zip(names, records, strict=True)]
    if len(set(names)) < len(names):
        names = [f"{n} · {r.meta.run_id}" for n, r in zip(names, records, strict=True)]
    return names


def pc_name(record: RunRecord) -> str:
    """The PC and what it is: the host name alone says nothing on another machine."""
    cpu = (record.machine.get("summary") or {}).get("cpu")
    return f"{record.meta.host} ({cpu})" if cpu else record.meta.host


def entries(record: RunRecord, peers: Peers, reg: Registry) -> list[Entry]:
    if peers.reference is None:
        return []
    runs = [record, *peers.others]
    return [Entry(pc_name(r), scores(peers.reference, r, reg)) for r in runs]


# --- score chart -----------------------------------------------------------------------------


def score_chart(items: Sequence[Entry], reg: Registry, reference: str) -> str:
    """Bars per module, one colour per PC; the dashed line is the reference (100). More PCs than
    distinguishable colours become several charts."""
    size = DASHBOARD_MAX_PCS
    groups = [items[i : i + size] for i in range(0, len(items), size)]
    return "".join(_one_chart(group, reg, reference) for group in groups)


def _one_chart(items: Sequence[Entry], reg: Registry, reference: str) -> str:
    modules = [d.id for d in reg.domains if any(d.id in e.scores.domains for e in items)]
    if not modules:
        return ""
    values = [e.scores.domains[m] for m in modules for e in items if m in e.scores.domains]
    scale = max(CHART_MIN_SCALE, *values)
    rows = []
    for module in modules:
        bars = "".join(_bar(e, module, i, scale) for i, e in enumerate(items, start=1))
        rows.append(
            f'<div class="row"><div>{esc(domain_label(module))}</div>'
            f'<div class="plot" style="--ref:{REFERENCE_SCORE / scale * CHART_BAR_PCT:.2f}%">{bars}</div></div>'
        )
    names = "".join(
        f'<span style="--c:var(--pc{i})">{esc(e.name)}</span>' for i, e in enumerate(items, start=1)
    )
    line = f'<span class="ref">{t("dashboard.reference_line", name=reference)}</span>'
    table = html_table(
        [t("compare.col.domain"), *(esc(e.name) for e in items)],
        [
            [esc(domain_label(m)), *(_number(e.scores.domains.get(m)) for e in items)]
            for m in modules
        ],
        num_cols=range(1, len(items) + 1),
    )
    return (
        f'<div class="card"><div class="legend">{names}{line}</div>'
        f'<div class="bars">{"".join(rows)}</div>'
        f'<details><summary class="small">{t("dashboard.as_table")}</summary>'
        f"{table}</details></div>"
    )


def _bar(entry: Entry, module: str, color: int, scale: float) -> str:
    value = entry.scores.domains.get(module)
    if value is None:
        return f'<div class="bar"><span class="mut">{t("dashboard.not_measured")}</span></div>'
    width = value / scale * CHART_BAR_PCT
    tip = esc(f"{entry.name} · {domain_label(module)}: {value:.0f}")
    return (
        f'<div class="bar" title="{tip}"><i style="width:{width:.2f}%;background:var(--pc{color})">'
        f"</i><span>{value:.0f}</span></div>"
    )


def _number(value: float | None) -> str:
    return "—" if value is None else f"{value:.0f}"


# --- summary tiles ---------------------------------------------------------------------------


def hero(record: RunRecord, peers: Peers, own: Scores | None) -> str:
    return (
        f'<div class="hero">{_score_card(record, peers, own)}<div class="grid">'
        + (_problems_tile(record.findings) + _tests_tile(record) + _conditions_tile(record))
        + "</div></div>"
    )


def _score_card(record: RunRecord, peers: Peers, own: Scores | None) -> str:
    if peers.reference is None:
        text = esc(tr(_no_reference(peers)))
        value = '<div class="big mut">—</div>'
    elif own is None or own.overall is None:
        value, text = '<div class="big mut">—</div>', esc(tr(_why_not_scored(own)))
    else:
        value = f'<div class="big">{own.overall:.0f}</div>'
        name = f"{run_name(peers.reference)}, {pc_name(peers.reference)}"
        if peers.reference.path.resolve() == record.path.resolve():
            text = t("dashboard.is_reference")
        else:
            text = t("dashboard.versus", name=name, metrics=own.metrics)
        busy = _busy(peers.reference)
        if busy:
            text += " " + t("dashboard.reference_busy", count=busy)
        if own.not_comparable:
            text += " " + esc(tr(_excluded(own)))
    return (
        f'<div class="card"><div class="mut">{t("dashboard.score")}</div>{value}'
        f'<p class="small mut">{text}</p></div>'
    )


def _why_not_scored(own: Scores | None) -> Text:
    if own is not None and own.domains:
        return T("dashboard.only_outside_overall")
    if own is not None and own.not_comparable:
        return _excluded(own)
    return T("dashboard.not_scored")


def _excluded(own: Scores) -> Text:
    """Tests left out of the score, with the reason."""
    items = [f"{n.bench_id} ({tr(n.reason)})" for n in own.not_comparable]
    return T("dashboard.excluded", count=len(items), items=items)


def _tile(title: str, value: str, note: str = "") -> str:
    return (
        f'<div class="card tile"><span class="mut">{title}</span><b>{value}</b>'
        f'<span class="small mut">{note}</span></div>'
    )


def _problems_tile(findings: Sequence[Finding]) -> str:
    counts = {s: sum(1 for f in findings if f.severity == s) for s in SEVERITY_ORDER}
    serious = [s for s in (Severity.CRITICAL, Severity.WARNING) if counts[s]]
    marks = "".join(severity_icon(s, str(counts[s])) for s in serious) or severity_icon(None, "0")
    return _tile(t("dashboard.problems"), marks, t("dashboard.notes", count=counts[Severity.INFO]))


def _tests_tile(record: RunRecord) -> str:
    total = len(record.results)
    done = sum(1 for r in record.results if r.status == Status.OK)
    failed = sum(1 for r in record.results if r.status == Status.FAILED)
    note = t("dashboard.failed", count=failed) if failed else t("dashboard.none_failed")
    return _tile(t("dashboard.tests"), f"{done}/{total}", note)


def _busy(record: RunRecord) -> int:
    """Tests started while other programs were using the CPU."""
    return sum(1 for r in record.results if r.conditions.get("quiet") is False)


def _conditions_tile(record: RunRecord) -> str:
    battery = any(r.conditions.get("on_battery") for r in record.results)
    note = t("report.on_battery") if battery else t("dashboard.busy_note")
    if standby := sum(1 for r in record.results if was_in_standby(r.conditions)):
        note = t("dashboard.standby_note", count=standby)
    measured = sum(1 for r in record.results if r.conditions.get("quiet") is not None)
    return _tile(t("dashboard.busy"), f"{_busy(record)}/{measured}", note)


# --- problems and guides ---------------------------------------------------------------------


def inline_code(text: str) -> str:
    """Escaped text with `commands` between backquotes as <code>."""
    return re.sub(r"`([^`]+)`", r"<code>\1</code>", esc(text))


def problems(record: RunRecord, cmd: str) -> str:
    """Problems grouped by the guide that answers them; notes are folded below."""
    findings = record.findings
    notice = _standby_notice(record, cmd)
    warning = f'<div class="card problem">{inline_code(tr(notice))}</div>' if notice else ""
    if not findings:
        return f'{warning}<p class="mut">{t("report.no_findings")}</p>'
    groups = applied(record)
    again = _repeat(record, cmd)
    serious = [g for g in groups if g.severity is not Severity.INFO]
    other = [f for f in findings if not any(f in g.findings for g in groups)]
    notes = [f for f in other if f.severity is Severity.INFO]
    parts = [_problem(g, again) for g in serious]
    parts += [_plain(f) for f in sorted_findings(other) if f.severity is not Severity.INFO]
    if not parts:
        parts.append(f"<p>{severity_icon(None, tr(T('dashboard.nothing_serious')))}</p>")
    minor = [_problem(g, again) for g in groups if g.severity is Severity.INFO]
    minor += [_plain(f) for f in sorted_findings(notes)]
    if minor:
        title = t("dashboard.minor", count=len(minor))
        parts.append(f"<details><summary><b>{title}</b></summary>{''.join(minor)}</details>")
    return warning + "".join(parts)


def _repeat(record: RunRecord, cmd: str) -> str:
    """The same level: another one measures another workload and cannot be compared."""
    return f"{cmd} run --level {record.meta.level} --only"


def _standby_notice(record: RunRecord, cmd: str) -> Text | None:
    """A slowed-down test can report problems the PC does not have: which ones, and what to do."""
    ids = [r.bench_id for r in record.results if was_in_standby(r.conditions)]
    if not ids:
        return None
    return T("dashboard.standby_notice", items=ids, cmd=f"{_repeat(record, cmd)} {','.join(ids)}")


def standby_markdown(record: RunRecord, cmd: str) -> list[str]:
    notice = _standby_notice(record, cmd)
    return [] if notice is None else ["", tr(notice)]


def _facts(findings: Sequence[Finding]) -> str:
    items = []
    for f in sorted_findings(findings):
        evidence = f'<br><span class="small mut">{esc(tr(f.evidence))}</span>' if f.evidence else ""
        items.append(f"<li>{esc(tr(f.message))}{evidence}</li>")
    return f"<ul>{''.join(items)}</ul>"


def _plain(f: Finding) -> str:
    return (
        f'<div class="card problem">{severity_icon(f.severity)} '
        f'<span class="small mut">{esc(domain_label(f.area))}</span>{_facts([f])}'
        f'<p class="small">{esc(tr(f.recommendation))}</p></div>'
    )


def _problem(group: Applied, repeat: str) -> str:
    guide = group.guide
    areas = ", ".join(dict.fromkeys(domain_label(f.area) for f in group.findings))
    steps = "".join(f"<li>{inline_code(s)}</li>" for s in guide.part("steps").splitlines())
    causes = ""
    if group.causes:
        causes = f"<p><b>{t('dashboard.causes')}</b></p>{_facts(group.causes)}"
    advice = dict.fromkeys(
        a for f in sorted_findings(group.findings) if (a := tr(f.recommendation))
    )
    if advice:
        items = "".join(f"<li>{esc(a)}</li>" for a in advice)
        causes = f"<p><b>{t('dashboard.advice')}</b></p><ul>{items}</ul>{causes}"
    undo = guide.part("undo")
    back = f"<p><b>{t('dashboard.undo')}</b> {inline_code(undo)}</p>" if undo else ""
    again = f"{repeat} {','.join(group.verify)}"
    sources = sorted({s for f in group.findings if (s := tr(f.source))})
    source = (
        f'<p class="small mut">{t("dashboard.sources", items=" · ".join(sources))}</p>'
        if sources
        else ""
    )
    return (
        f'<div class="card problem">{severity_icon(group.severity)} '
        f'<span class="small mut">{esc(areas)}</span><h3>{esc(guide.part("title"))}</h3>'
        f"{_facts(group.findings)}<details><summary>{t('dashboard.how_to')}</summary>"
        f"<p>{esc(guide.part('why'))}</p>{causes}<ol>{steps}</ol>{back}"
        f"<p><b>{t('dashboard.verify')}</b> <code>{esc(again)}</code></p>{source}</details></div>"
    )


def guides_markdown(record: RunRecord, cmd: str) -> list[str]:
    out: list[str] = []
    repeat = _repeat(record, cmd)
    for group in applied(record):
        guide = group.guide
        out += ["", f"### {guide.part('title')}", "", guide.part("why"), ""]
        if group.causes:
            out += [tr(T("dashboard.causes")), ""]
            out += [*(f"- {tr(c.message)}" for c in sorted_findings(group.causes)), ""]
        out += [f"{i}. {s}" for i, s in enumerate(guide.part("steps").splitlines(), start=1)]
        if guide.part("undo"):
            out += ["", f"{tr(T('dashboard.undo'))} {guide.part('undo')}"]
        out += ["", f"{tr(T('dashboard.verify'))} `{repeat} {','.join(group.verify)}`"]
    return out


def score_markdown(record: RunRecord, peers: Peers, items: Sequence[Entry]) -> list[str]:
    """The overall score never stands alone: it comes with the modules and its limits."""
    if peers.reference is None:
        return ["", tr(_no_reference(peers))]
    own = items[0].scores
    out = []
    if own.overall is None:
        out += ["", tr(_why_not_scored(own))]
    else:
        line = T("dashboard.score_line", score=own.overall, name=run_name(peers.reference))
        out += ["", tr(line)]
        if own.not_comparable:
            out += ["", tr(_excluded(own))]
    if own.domains:
        out += ["", score_table(own)]
    if busy := _busy(peers.reference):
        out += ["", tr(T("dashboard.reference_busy", count=busy))]
    return [*out, *(f"\n{tr(n)}" for n in _unreadable(peers))]


def score_table(own: Scores) -> str:
    headers = [tr(T(f"compare.col.{c}")) for c in ("domain", "score")]
    return md_table(headers, [[domain_label(d), f"{v:.0f}"] for d, v in own.domains.items()])


def _no_reference(peers: Peers) -> Text:
    if peers.missing:
        return T("dashboard.reference_missing", run=peers.missing)
    return T("dashboard.no_reference")


def _unreadable(peers: Peers) -> list[Text]:
    if not peers.unreadable:
        return []
    return [T("dashboard.unreadable", count=len(peers.unreadable), items=list(peers.unreadable))]


def performance_section(record: RunRecord, peers: Peers, reg: Registry, items: list[Entry]) -> str:
    kinds = {d.id: d.kind for d in reg.domains}
    if not any(kinds.get(r.domain) is not DomainKind.STATE and r.metrics for r in record.results):
        return ""  # a scan of the PC's state has no performance to show
    title = f'<h2 id="scores">{t("dashboard.by_module")}</h2>'
    if peers.reference is None:
        return f'{title}<p class="mut">{esc(tr(_no_reference(peers)))}</p>'
    chart = score_chart(items, reg, run_name(peers.reference))
    notes = [tr(T("dashboard.score_legend")), *(tr(n) for n in _unreadable(peers))]
    return title + chart + "".join(f'<p class="small mut">{esc(n)}</p>' for n in notes)
