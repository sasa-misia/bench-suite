"""The top of the HTML report: scores, state of the PC and what to fix, readable at a glance.

Plain HTML and CSS, no scripts: the file opens anywhere, also offline and from a USB drive.
"""

from __future__ import annotations

import re
from collections.abc import Sequence
from dataclasses import dataclass

from benchsuite.core.i18n import T
from benchsuite.core.model import Finding, Severity, Status
from benchsuite.core.registry import DomainKind, Registry
from benchsuite.core.results import RunRecord
from benchsuite.parameters.report import CHART_BAR_PCT, CHART_MIN_SCALE
from benchsuite.report.blocks import (
    domain_label,
    esc,
    html_table,
    severity_icon,
    sorted_findings,
    tr,
)
from benchsuite.report.guides import SEVERITIES, Applied, applied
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
    """Bars per module, one colour per PC; the dashed line is the reference (100)."""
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
        text = (
            t("dashboard.reference_missing", run=peers.missing)
            if peers.missing
            else t("dashboard.no_reference")
        )
        value = '<div class="big mut">—</div>'
    elif own is None or own.overall is None:
        value, text = '<div class="big mut">—</div>', t("dashboard.not_scored")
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
    return (
        f'<div class="card"><div class="mut">{t("dashboard.score")}</div>{value}'
        f'<p class="small mut">{text}</p></div>'
    )


def _tile(title: str, value: str, note: str = "") -> str:
    return (
        f'<div class="card tile"><span class="mut">{title}</span><b>{value}</b>'
        f'<span class="small mut">{note}</span></div>'
    )


def _problems_tile(findings: Sequence[Finding]) -> str:
    counts = {s: sum(1 for f in findings if f.severity == s) for s in SEVERITIES}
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
    return _tile(t("dashboard.busy"), f"{_busy(record)}/{len(record.results)}", note)


# --- problems and guides ---------------------------------------------------------------------


def inline_code(text: str) -> str:
    """Escaped text with `commands` between backquotes as <code>."""
    return re.sub(r"`([^`]+)`", r"<code>\1</code>", esc(text))


def problems(findings: Sequence[Finding], cmd: str) -> str:
    """Problems grouped by the guide that answers them; notes are folded below."""
    if not findings:
        return f'<p class="mut">{t("report.no_findings")}</p>'
    groups = applied(findings)
    serious = [g for g in groups if g.severity is not Severity.INFO]
    other = [f for f in findings if not any(f in g.findings for g in groups)]
    notes = [f for f in other if f.severity is Severity.INFO]
    parts = [_problem(g, cmd) for g in serious]
    parts += [_plain(f) for f in sorted_findings(other) if f.severity is not Severity.INFO]
    if not parts:
        parts.append(f"<p>{severity_icon(None, tr(T('dashboard.nothing_serious')))}</p>")
    minor = [_problem(g, cmd) for g in groups if g.severity is Severity.INFO]
    minor += [_plain(f) for f in sorted_findings(notes)]
    if minor:
        title = t("dashboard.minor", count=len(minor))
        parts.append(f"<details><summary><b>{title}</b></summary>{''.join(minor)}</details>")
    return "".join(parts)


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


def _problem(group: Applied, cmd: str) -> str:
    guide = group.guide
    areas = ", ".join(dict.fromkeys(domain_label(f.area) for f in group.findings))
    steps = "".join(f"<li>{inline_code(s)}</li>" for s in guide.part("steps").splitlines())
    causes = ""
    if group.causes:
        causes = f"<p><b>{t('dashboard.causes')}</b></p>{_facts(group.causes)}"
    undo = guide.part("undo")
    back = f"<p><b>{t('dashboard.undo')}</b> {inline_code(undo)}</p>" if undo else ""
    again = f"{cmd} run --only {','.join(guide.verify)}"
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


def guides_markdown(findings: Sequence[Finding], cmd: str) -> list[str]:
    out: list[str] = []
    for group in applied(findings):
        guide = group.guide
        out += ["", f"### {guide.part('title')}", "", guide.part("why"), ""]
        if group.causes:
            out += [tr(T("dashboard.causes")), ""]
            out += [*(f"- {tr(c.message)}" for c in sorted_findings(group.causes)), ""]
        out += [f"{i}. {s}" for i, s in enumerate(guide.part("steps").splitlines(), start=1)]
        if guide.part("undo"):
            out += ["", f"{tr(T('dashboard.undo'))} {guide.part('undo')}"]
        out += ["", f"{tr(T('dashboard.verify'))} `{cmd} run --only {','.join(guide.verify)}`"]
    return out


def performance_section(record: RunRecord, peers: Peers, reg: Registry, items: list[Entry]) -> str:
    kinds = {d.id: d.kind for d in reg.domains}
    if not any(kinds.get(r.domain) is not DomainKind.STATE and r.metrics for r in record.results):
        return ""  # a scan of the PC's state has no performance to show
    title = f'<h2 id="scores">{t("dashboard.by_module")}</h2>'
    if peers.reference is None:
        return f'{title}<p class="mut">{t("dashboard.no_reference")}</p>'
    chart = score_chart(items, reg, run_name(peers.reference))
    return f'{title}{chart}<p class="small mut">{t("dashboard.score_legend")}</p>'
