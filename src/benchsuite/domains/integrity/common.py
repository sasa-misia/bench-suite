"""Shared pieces of the integrity checks."""

from __future__ import annotations

from collections.abc import Sequence

from benchsuite.core.i18n import T, UserText
from benchsuite.core.model import Finding, Severity

AREA = "integrity"
REPAIR_WINDOWS = T("integrity.repair.windows")


def not_read(bench: str, errors: Sequence[str]) -> list[Finding]:
    """What could not be checked is said, never counted as intact."""
    if not errors:
        return []
    return [
        Finding(
            f"{bench}.partial",
            Severity.INFO,
            AREA,
            T("integrity.partial.message", count=len(errors)),
            evidence="; ".join(errors[:8]),
            recommendation=T("integrity.partial.recommendation"),
        )
    ]


def finding(
    name: str, severity: Severity, message: UserText, evidence: str, todo: UserText
) -> Finding:
    return Finding(
        f"integrity.{name}",
        severity,
        AREA,
        message,
        evidence=evidence,
        recommendation=todo,
        source=T("integrity.source"),
    )
