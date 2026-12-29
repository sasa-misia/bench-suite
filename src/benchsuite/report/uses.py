"""Is this PC enough for a use? One verdict per use, from the limits in parameters/uses.py.

Unlike the scores it needs no other PC. A verdict rests on every check of its use: when one was
not measured, or was measured while the PC was busy or in standby, there is no verdict.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from enum import StrEnum

from benchsuite.core.conditions import was_in_standby, was_too_busy
from benchsuite.core.i18n import T
from benchsuite.core.model import Better, Metric
from benchsuite.core.results import RunRecord
from benchsuite.core.units import format_value
from benchsuite.parameters.uses import USES, Check, Use
from benchsuite.report.blocks import chip, esc, fold, html_table, md_table, tr


class Verdict(StrEnum):
    GOOD = "good"
    FAIR = "fair"
    POOR = "poor"
    UNKNOWN = "unknown"


EDGE = {Verdict.GOOD: "none", Verdict.FAIR: "warning", Verdict.POOR: "critical"}
CHIP = {Verdict.GOOD: "good", Verdict.FAIR: "warn", Verdict.POOR: "crit", Verdict.UNKNOWN: "mut"}


@dataclass(frozen=True)
class Measured:
    check: Check
    metric: Metric | None  # None: tried, and this PC cannot do it
    value: float
    passed: bool


@dataclass(frozen=True)
class UseResult:
    use: Use
    verdict: Verdict
    checks: tuple[Measured, ...]  # what decided it: the failed checks, or all those passed


def _measure(record: RunRecord, check: Check) -> Measured | None:
    direct = None if check.direct is None else _measure(record, check.direct)
    if direct is not None:
        return direct
    result = record.result(check.bench_id)
    if result is None or was_in_standby(result.conditions) or was_too_busy(result.conditions):
        return None
    lower = check.better is Better.LOWER
    found = [
        (m, (m.summary.max if lower else m.summary.min) if check.worst_sample else m.value)
        for m in result.metrics
        if m.key in check.keys
    ]
    if not found:
        tried = check.tried_fact and result.info.get(check.tried_fact)
        return Measured(check, None, 0.0, passed=False) if tried else None
    metric, value = (min if lower else max)(found, key=lambda pair: pair[1])
    return Measured(check, metric, value, value <= check.limit if lower else value >= check.limit)


def judge(record: RunRecord, use: Use) -> UseResult:
    good = [_measure(record, c) for c in use.good]
    fair = [_measure(record, c) for c in use.fair]
    known = tuple(m for m in good if m is not None)
    if len(known) < len(good):
        return UseResult(use, Verdict.UNKNOWN, known)
    if all(m.passed for m in known):
        return UseResult(use, Verdict.GOOD, known)
    limits = tuple(m for m in known if not m.passed)
    known_fair = tuple(m for m in fair if m is not None)
    if len(known_fair) < len(fair):
        return UseResult(use, Verdict.UNKNOWN, known_fair)
    if all(m.passed for m in known_fair):
        return UseResult(use, Verdict.FAIR, limits)
    return UseResult(use, Verdict.POOR, tuple(m for m in known_fair if not m.passed))


def judge_all(record: RunRecord) -> list[UseResult]:
    """Empty when the run measured none of the uses (a scan, a single unrelated test)."""
    results = [judge(record, u) for u in USES]
    return results if any(r.verdict is not Verdict.UNKNOWN for r in results) else []


def _verdict(r: UseResult) -> str:
    return tr(T(f"uses.verdict.{r.verdict.value}"))


def _evidence(m: Measured) -> str:
    """The measured value next to the limit it was held against."""
    if m.metric is None:
        return tr(T(f"uses.absent.{m.check.tried_fact}"))
    value = format_value(m.value, m.metric.unit)
    sign = "≤" if m.check.better is Better.LOWER else "≥"
    limit = f"{sign} {format_value(m.check.limit, m.metric.unit)}"
    return tr(T("uses.evidence", metric=m.metric.title, value=value, limit=limit))


def _meaning(r: UseResult) -> str:
    if r.verdict is Verdict.UNKNOWN:
        return tr(T("uses.unknown"))
    return tr(T(f"uses.{r.use.id}.{r.verdict.value}"))


def section(record: RunRecord) -> str:
    results = judge_all(record)
    if not results:
        return ""
    cards = "".join(
        f'<article class="card use edge-{EDGE.get(r.verdict, "")}"><h3>{esc(tr(T(f"uses.{r.use.id}.title")))}'
        f"</h3>{chip(_verdict(r), CHIP[r.verdict])}"
        f'<p class="small">{esc(_meaning(r))}</p>'
        + "".join(f'<p class="small mut">{esc(_evidence(m))}</p>' for m in r.checks)
        + "</article>"
        for r in results
    )
    sources = "".join(
        f"<li><b>{esc(tr(T(f'uses.{r.use.id}.title')))}</b>: {esc(tr(T(f'uses.{r.use.id}.source')))}"
        "</li>"
        for r in results
    )
    how = fold(esc(tr(T("uses.sources"))), f'<ul class="small">{sources}</ul>')
    note = f'<p class="small mut">{esc(tr(T("uses.note")))}</p>'
    title = f'<h2 id="uses">{esc(tr(T("uses.heading")))}</h2>'
    return f'{title}<div class="uses">{cards}</div>{note}{how}'


def _rows(records: Sequence[tuple[str, RunRecord]]) -> list[tuple[str, list[UseResult]]]:
    """Every PC, or none when no PC has a verdict."""
    if not any(judge_all(r) for _, r in records):
        return []
    return [(name, [judge(r, u) for u in USES]) for name, r in records]


def table(records: Sequence[tuple[str, RunRecord]]) -> str:
    """A PC per row, a use per column (comparison page)."""
    rows = _rows(records)
    if not rows:
        return ""
    heads = ["", *(esc(tr(T(f"uses.{u.id}.title"))) for u in USES)]
    body = [
        [f"<b>{esc(name)}</b>", *(
            chip(_verdict(r), CHIP[r.verdict], "; ".join(_evidence(m) for m in r.checks))
            for r in results
        )]
        for name, results in rows
    ]  # fmt: skip
    title = f'<h2 id="uses">{esc(tr(T("uses.heading_n")))}</h2>'
    note = f'<p class="small mut">{esc(tr(T("uses.note")))}</p>'
    return f'{title}<div class="card scroll">{html_table(heads, body)}</div>{note}'


def markdown(records: Sequence[tuple[str, RunRecord]]) -> list[str]:
    rows = _rows(records)
    if not rows:
        return []
    heads = ["", *(tr(T(f"uses.{u.id}.title")) for u in USES)]
    body = [[name, *(_verdict(r) for r in results)] for name, results in rows]
    out = ["", f"## {tr(T('uses.heading_n' if len(records) > 1 else 'uses.heading'))}", ""]
    out += [md_table(heads, body), "", tr(T("uses.note"))]
    if len(rows) == 1:
        out += ["", *(f"- {_evidence(m)}" for r in rows[0][1] for m in r.checks)]
    return out
