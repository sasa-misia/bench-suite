"""Pure logic of pcstate.disk_usage: measured categories to metrics, table rows and findings."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any

from benchsuite.core.i18n import T, Text, UserText
from benchsuite.core.model import Better, Finding, Metric, Severity
from benchsuite.domains.pcstate.common import AREA, gb, joined
from benchsuite.domains.pcstate.disk_categories import JUNK, Category
from benchsuite.domains.pcstate.leftovers import RULE
from benchsuite.domains.pcstate.scan import SizeResult, describe
from benchsuite.parameters.pcstate import JUNK_FINDING_MIN_GB, RECLAIMABLE_WARN_GB
from benchsuite.parameters.system import SYSTEM_FREE_WARN_PCT

PARTIAL = T("pcstate.disk_usage.note.partial")


@dataclass(frozen=True)
class Measured:
    category: Category
    size: SizeResult


def size_cell(s: SizeResult) -> float | Text:
    """GB for a table cell: a number when exact, "at least" when partial, "n/a" when unknown."""
    if not s.known:
        return T("pcstate.common.not_available")
    if s.lower_bound:
        return T("pcstate.common.at_least_gb", gb=gb(s.bytes))
    return gb(s.bytes)


def category_row(m: Measured) -> dict[str, Any]:
    s = m.size
    absent = T("pcstate.disk_usage.note.absent") if not s.exists else ""
    return {
        "category": m.category.title,
        "kind": T("pcstate.disk_usage.kind.junk")
        if m.category.kind == JUNK
        else T("pcstate.disk_usage.kind.info"),
        "size_gb": size_cell(s),
        "files": s.files if s.known else None,
        "notes": describe(s) or absent,
        "advice": m.category.advice,
    }


def category_metrics(measured: Sequence[Measured]) -> list[Metric]:
    """One metric per category found here, plus the reclaimable total (junk only)."""
    out = []
    junk = [m for m in measured if m.category.kind == JUNK and m.size.known]
    partial = any(m.size.lower_bound for m in junk)
    out.append(
        Metric.of(
            "reclaimable_gb",
            T("pcstate.disk_usage.metric.reclaimable_gb"),
            "GB",
            Better.LOWER,
            gb(sum(m.size.bytes for m in junk)),
            PARTIAL if partial else T("pcstate.disk_usage.note.junk_only"),
        )
    )
    for m in measured:
        if not m.size.exists or not m.size.known:
            continue
        out.append(
            Metric.of(
                f"disk_{m.category.id}_gb",
                m.category.title,
                "GB",
                Better.LOWER if m.category.kind == JUNK else Better.INFO,
                gb(m.size.bytes),
                PARTIAL if m.size.lower_bound else "",
            )
        )
    return out


def _gb_item(name: UserText, s: SizeResult) -> Text:
    return T("pcstate.disk_usage.item", name=name, size=size_cell(s))


def category_findings(measured: Sequence[Measured]) -> list[Finding]:
    junk = sorted(
        (m for m in measured if m.category.kind == JUNK and m.size.known),
        key=lambda m: -m.size.bytes,
    )
    out = []
    total = sum(m.size.bytes for m in junk) / 1e9
    if total >= RECLAIMABLE_WARN_GB:
        partial = any(m.size.lower_bound for m in junk)
        out.append(
            Finding(
                "pcstate.reclaimable_space",
                Severity.WARNING,
                AREA,
                T(
                    "pcstate.disk_usage.finding.reclaimable_space.message",
                    size=T("pcstate.common.at_least_gb", gb=round(total, 1))
                    if partial
                    else round(total, 1),
                ),
                evidence=joined([_gb_item(m.category.title, m.size) for m in junk[:6]]),
                recommendation=T("pcstate.disk_usage.finding.reclaimable_space.recommendation"),
                source=T(
                    "pcstate.disk_usage.finding.reclaimable_space.source",
                    threshold=RECLAIMABLE_WARN_GB,
                ),
            )
        )
    for m in junk:
        size = m.size.bytes / 1e9
        if size < JUNK_FINDING_MIN_GB:
            continue
        notes = describe(m.size)
        params = {"files": m.size.files, "path": m.size.path}
        out.append(
            Finding(
                f"pcstate.junk_{m.category.id}",
                Severity.INFO,
                AREA,
                _gb_item(m.category.title, m.size),
                evidence=T("pcstate.disk_usage.finding.junk.evidence_notes", notes=notes, **params)
                if notes
                else T("pcstate.disk_usage.finding.junk.evidence", **params),
                recommendation=m.category.advice,
                source=T("pcstate.disk_usage.finding.junk.source", threshold=JUNK_FINDING_MIN_GB),
            )
        )
    return out


def leftover_findings(
    sized: Sequence[SizeResult], total_bytes: int, partial: bool
) -> list[Finding]:
    """`sized`: the leftover folders reported (biggest first); `partial`: the total is a minimum
    (folders capped, unreadable or not measured in time)."""
    if not sized:
        return []
    total = round(total_bytes / 1e9, 1)
    return [
        Finding(
            "pcstate.possible_leftovers",
            Severity.INFO,
            AREA,
            T(
                "pcstate.disk_usage.finding.possible_leftovers.message",
                count=len(sized),
                size=T("pcstate.common.at_least_gb", gb=total) if partial else total,
            ),
            evidence=joined([_gb_item(r.path, r) for r in sized[:8]]),
            recommendation=T("pcstate.disk_usage.finding.possible_leftovers.recommendation"),
            source=RULE,
        )
    ]


def free_space_findings(free_gb: float, total_gb: float, reclaimable_gb: float) -> list[Finding]:
    pct = free_gb / total_gb * 100 if total_gb else 0.0
    if pct >= SYSTEM_FREE_WARN_PCT:
        return []
    return [
        Finding(
            "pcstate.low_free_space",
            Severity.WARNING,
            AREA,
            T("pcstate.disk_usage.finding.low_free_space.message", free_gb=free_gb, pct=pct),
            evidence=T("pcstate.disk_usage.finding.low_free_space.evidence", gb=reclaimable_gb),
            recommendation=T("pcstate.disk_usage.finding.low_free_space.recommendation"),
            source=T("pcstate.disk_usage.finding.low_free_space.source"),
        )
    ]
