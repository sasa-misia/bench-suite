"""The score grid: one row per PC, one column per module, each cell a number with its bar.

One component for the run report and the comparison: it scales to any number of PCs (no
colour per PC to tell apart) and bars of one module line up in a column, easy to compare.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass

from benchsuite.core.i18n import T, Text
from benchsuite.core.registry import DomainKind, Registry
from benchsuite.core.results import RunRecord
from benchsuite.parameters.report import CHART_MIN_SCALE
from benchsuite.parameters.stats import NOISE_FLOOR_PCT
from benchsuite.report import pcs
from benchsuite.report.blocks import chip, domain_label, esc, md_table, tr
from benchsuite.report.score import REFERENCE_SCORE, Scores

OVERALL = "overall"


@dataclass(frozen=True)
class Entry:
    """One PC (one run) of the grid."""

    name: str  # the PC
    note: str  # what tells it apart: the run, its main hardware
    scores: Scores
    role: str = ""  # "ref" (the reference), "this" (the run of the report), "" otherwise
    anchor: str = ""  # id of its card on the page, when there is one
    measured: frozenset[str] = frozenset()  # modules where the run has metrics


def measured(record: RunRecord) -> frozenset[str]:
    """Modules the run measured: where a score is missing, it tells "not measured" from
    "measured but not compared"."""
    return frozenset(r.domain for r in record.results if r.metrics)


def _columns(items: Sequence[Entry], reg: Registry) -> list[str]:
    modules = [d.id for d in reg.domains if any(d.id in e.scores.domains for e in items)]
    overall = any(e.scores.overall is not None for e in items)
    return ([OVERALL] if overall else []) + modules


def _value(entry: Entry, column: str) -> float | None:
    return entry.scores.overall if column == OVERALL else entry.scores.domains.get(column)


def _title(column: str) -> str:
    return tr(T("matrix.overall")) if column == OVERALL else domain_label(column)


def different_tests(items: Sequence[Entry]) -> Text | None:
    """A warning when the overall scores of a ranking do not rest on the same number of tests."""
    counts = {e.scores.tests for e in items if e.scores.overall is not None}
    return T("matrix.different_tests") if len(counts) > 1 else None


def legend() -> Text:
    """What the colours and numbers of the score views mean."""
    return T("matrix.legend", noise=NOISE_FLOOR_PCT)


def tone(value: float) -> tuple[str, str]:
    """Better, worse or the same as the reference (100): the CSS class and an arrow, so the
    colour never speaks alone. Assumption: a score within ±NOISE_FLOOR_PCT of 100 is "the same".
    That is the noise floor of one metric applied to an aggregate of ratios, which has no
    confidence interval of its own; the metric tables keep their own verdicts (CI + floor)."""
    if abs(value - REFERENCE_SCORE) < NOISE_FLOOR_PCT:
        return "same", "="
    return ("up", "▲") if value > REFERENCE_SCORE else ("down", "▼")


def _missing(entry: Entry, column: str) -> str:
    """Why a cell has no score: nothing measured, or measured but not compared."""
    if column == OVERALL:
        return tr(T("matrix.no_overall"))
    if column in entry.measured:
        return tr(T("matrix.not_compared"))
    return tr(T("dashboard.not_measured"))


def _cell(entry: Entry, column: str) -> str:
    """A number on a tint: blue above the reference, orange below, grey within the noise."""
    value = _value(entry, column)
    if value is None:
        return f'<td class="na" title="{esc(_missing(entry, column))}">—</td>'
    css, arrow = tone(value)
    label = f"{entry.name} · {_title(column)}"
    return (
        f'<td class="{css}" title="{esc(label)}: {value:.0f}"><b>{value:.0f}</b>'
        f'<span class="arrow" aria-hidden="true">{arrow}</span></td>'
    )


def _role(entry: Entry) -> str:
    if entry.role == "ref":
        return chip(tr(T("matrix.reference")), "ref")
    if entry.role == "this":
        return chip(tr(T("matrix.this_run")), "info")
    return ""


def _name(e: Entry) -> str:
    name = f'<a href="#{e.anchor}">{esc(e.name)}</a>' if e.anchor else esc(e.name)
    return f'<span class="who" title="{esc(e.note)}">{name} {_role(e)}</span>'


def ranking(items: Sequence[Entry]) -> str:
    """The overall score of every PC as one bar each, best first: the one chart to compare."""
    scored = sorted(
        (e for e in items if e.scores.overall is not None),
        key=lambda e: e.scores.overall or 0.0,
        reverse=True,
    )
    if not scored:
        return ""
    scale = max(CHART_MIN_SCALE, *(e.scores.overall or 0.0 for e in scored))
    ref = REFERENCE_SCORE / scale * 100.0
    rows = []
    for e in scored:
        value = e.scores.overall or 0.0
        css, arrow = tone(value)
        rows.append(
            f'<div class="rank-row {e.role}"><div>{_name(e)}<span class="mut small">{esc(e.note)}'
            f' · {esc(tr(pcs.coverage(e.scores)))}</span></div><div class="rank-bar {css}" style="--w:{value / scale * 100:.1f}%;'
            f'--ref:{ref:.1f}%"><i></i></div><b class="rank-num">{value:.0f}'
            f'<span class="arrow" aria-hidden="true">{arrow}</span></b></div>'
        )
    return f'<div class="card ranking">{"".join(rows)}</div>'


def score_matrix(items: Sequence[Entry], reg: Registry) -> str:
    """Modules side by side: numbers only, tinted, one row per PC."""
    columns = _columns(items, reg)
    if not columns:
        return ""
    kinds = {d.id: d.kind for d in reg.domains}
    aside = tr(T("matrix.aside"))
    head = "".join(
        f'<th class="aside" title="{esc(aside)}">{esc(_title(c))} *</th>'
        if c != OVERALL and kinds.get(c) is not DomainKind.PERFORMANCE
        else f"<th>{esc(_title(c))}</th>"
        for c in columns
    )
    rows = "".join(
        f'<tr class="{e.role}"><th scope="row">{_name(e)}</th>'
        + "".join(_cell(e, c) for c in columns)
        + "</tr>"
        for e in items
    )
    pc = esc(tr(T("pc.col.pc")))
    table = f"<table><thead><tr><th>{pc}</th>{head}</tr></thead><tbody>{rows}</tbody></table>"
    return f'<div class="card matrix"><div class="scroll">{table}</div></div>'


def matrix_markdown(items: Sequence[Entry], reg: Registry) -> str:
    columns = _columns(items, reg)
    if not columns:
        return ""
    roles = {"ref": tr(T("matrix.reference")), "this": tr(T("matrix.this_run"))}
    rows = [
        [
            e.name + (f" ({roles[e.role]})" if e.role else ""),
            *("—" if (v := _value(e, c)) is None else f"{v:.0f}" for c in columns),
        ]
        for e in items
    ]
    return md_table([tr(T("pc.col.pc")), *(_title(c) for c in columns)], rows)
