"""Problem cards: what was found in a line or two; evidence and the step-by-step guide folded.

Problems are grouped by the guide that answers them (`report/guides.py`); notes are folded
below the problems. Plain HTML, no scripts.
"""

from __future__ import annotations

import re
from collections.abc import Sequence

from benchsuite.core.conditions import was_in_standby
from benchsuite.core.i18n import T, Text
from benchsuite.core.model import Finding, Severity
from benchsuite.core.results import RunRecord
from benchsuite.report.blocks import (
    chip,
    domain_label,
    esc,
    fold,
    severity_icon,
    sorted_findings,
    tr,
)
from benchsuite.report.guides import Applied, applied


def t(key: str, **params: object) -> str:
    return esc(tr(T(key, **params)))


def inline_code(text: str) -> str:
    """Escaped text with `commands` between backquotes as <code>."""
    return re.sub(r"`([^`]+)`", r"<code>\1</code>", esc(text))


def repeat_command(record: RunRecord, cmd: str) -> str:
    """The same level: another one measures another workload and cannot be compared."""
    return f"{cmd} run --level {record.meta.level} --only"


def standby_notice(record: RunRecord, cmd: str) -> Text | None:
    """A slowed-down test can report problems the PC does not have: which ones, and what to do."""
    ids = [r.bench_id for r in record.results if was_in_standby(r.conditions)]
    if not ids:
        return None
    command = f"{repeat_command(record, cmd)} {','.join(ids)}"
    return T("dashboard.standby_notice", items=ids, cmd=command)


def problems(record: RunRecord, cmd: str) -> str:
    """Problems first, most severe first; notes and optional improvements folded below."""
    findings = record.findings
    notice = standby_notice(record, cmd)
    warning = f'<div class="card problem warn">{inline_code(tr(notice))}</div>' if notice else ""
    if not findings:
        return f'{warning}<p class="mut">{t("report.no_findings")}</p>'
    groups = applied(record)
    again = repeat_command(record, cmd)
    answered = [f for g in groups for f in g.findings]
    other = [f for f in sorted_findings(findings) if f not in answered]
    parts = [_guided(g, again) for g in groups if g.severity is not Severity.INFO]
    parts += [_plain(f) for f in other if f.severity is not Severity.INFO]
    if not parts:
        parts.append(f"<p>{severity_icon(None, tr(T('dashboard.nothing_serious')))}</p>")
    minor = [_guided(g, again) for g in groups if g.severity is Severity.INFO]
    minor += [_plain(f) for f in other if f.severity is Severity.INFO]
    if minor:
        title = f"<b>{t('dashboard.minor', count=len(minor))}</b>"
        parts.append(fold(title, f'<div class="problems">{"".join(minor)}</div>', "minor"))
    return warning + f'<div class="problems">{"".join(parts)}</div>'


def _head(severity: Severity, areas: Sequence[str], title: str) -> str:
    chips = "".join(chip(a) for a in dict.fromkeys(areas))
    return f'<div class="problem-head">{severity_icon(severity)}{chips}</div><h3>{esc(title)}</h3>'


def _messages(findings: Sequence[Finding]) -> str:
    items = "".join(f"<li>{esc(tr(f.message))}</li>" for f in sorted_findings(findings))
    return f'<ul class="facts">{items}</ul>'


def _evidence(findings: Sequence[Finding]) -> str:
    """What was measured, one line per finding, folded: it is the proof, not the message."""
    items = [
        f'<li>{esc(tr(f.message))}<br><span class="small mut">{esc(tr(f.evidence))}</span></li>'
        for f in sorted_findings(findings)
        if f.evidence
    ]
    return fold(t("problem.evidence"), f"<ul>{''.join(items)}</ul>") if items else ""


def _sources(findings: Sequence[Finding]) -> str:
    sources = sorted({s for f in findings if (s := tr(f.source))})
    if not sources:
        return ""
    return f'<p class="small mut">{t("dashboard.sources", items=" · ".join(sources))}</p>'


def _plain(f: Finding) -> str:
    """A finding with no guide: its own advice is the solution."""
    advice = tr(f.recommendation)
    solution = fold(t("problem.solution"), f"<p>{esc(advice)}</p>{_sources([f])}") if advice else ""
    title = tr(f.message)
    return (
        f'<div class="card problem edge-{f.severity.value}">'
        f"{_head(f.severity, [domain_label(f.area)], title)}"
        f"{_evidence([f])}{solution}</div>"
    )


def _guided(group: Applied, repeat: str) -> str:
    guide = group.guide
    steps = "".join(f"<li>{inline_code(s)}</li>" for s in guide.part("steps").splitlines())
    parts = [f"<p>{esc(guide.part('why'))}</p>"]
    advice = dict.fromkeys(
        a for f in sorted_findings(group.findings) if (a := tr(f.recommendation))
    )
    if advice:
        items = "".join(f"<li>{esc(a)}</li>" for a in advice)
        parts.append(f"<p><b>{t('dashboard.advice')}</b></p><ul>{items}</ul>")
    if group.causes:
        parts.append(f"<p><b>{t('dashboard.causes')}</b></p>{_messages(group.causes)}")
    parts.append(f'<ol class="steps">{steps}</ol>')
    undo = guide.part("undo")
    if undo:
        parts.append(f"<p><b>{t('dashboard.undo')}</b> {inline_code(undo)}</p>")
    again = f"{repeat} {','.join(group.verify)}"
    parts.append(f"<p><b>{t('dashboard.verify')}</b> <code>{esc(again)}</code></p>")
    parts.append(_sources(group.findings))
    areas = [domain_label(f.area) for f in group.findings]
    return (
        f'<div class="card problem edge-{group.severity.value}" id="fix-{guide.id}">'
        f"{_head(group.severity, areas, guide.part('title'))}{_messages(group.findings)}"
        f"{_evidence(group.findings)}{fold(t('dashboard.how_to'), ''.join(parts))}</div>"
    )


def guides_markdown(record: RunRecord, cmd: str) -> list[str]:
    out: list[str] = []
    notice = standby_notice(record, cmd)
    if notice is not None:
        out += ["", tr(notice)]
    repeat = repeat_command(record, cmd)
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
