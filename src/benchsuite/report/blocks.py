"""Shared building blocks of the reports: value formatting, labels, HTML page shell, tables.

Both the single-run report and the comparison use these, so a metric looks the same everywhere.
Every visible word comes from the catalogs (core.i18n); values are data.
"""

from __future__ import annotations

import html
from collections.abc import Sequence
from typing import Any

from benchsuite.core.i18n import FALLBACK, T, Text, UserText, catalog, current, render
from benchsuite.core.model import Finding, Metric, Severity, Status
from benchsuite.core.units import format_value
from benchsuite.report.style import CSS

SEVERITY_ORDER = {Severity.CRITICAL: 0, Severity.WARNING: 1, Severity.INFO: 2}
BETTER_ARROW = {"higher": "↑", "lower": "↓", "info": ""}


def tr(text: UserText | None) -> str:
    return render(text)


def has_key(key: str) -> bool:
    return key in catalog(current()) or key in catalog(FALLBACK)


def label(name: str) -> str:
    """Label of an info field or table column: `field.<name>` when the catalog has it."""
    key = f"field.{name}"
    return render(T(key)) if has_key(key) else name


def status_label(status: Status) -> str:
    return render(T(f"status.{status.value}"))


def severity_label(severity: Severity) -> str:
    return render(T(f"severity.{severity.value}"))


def domain_label(domain_id: str) -> str:
    key = f"domain.{domain_id}.title"
    return render(T(key)) if has_key(key) else domain_id


def metric_value(m: Metric) -> str:
    return format_value(m.value, m.unit)


def metric_spread(m: Metric) -> str:
    """Repeats: CI of the median as ±% (n, CV, coverage); series: the 5-95th percentile range."""
    s = m.summary
    if s.n < 2:
        return render(T("report.single_sample"))
    if s.series:
        return render(
            T(
                "report.series_range",
                low=format_value(s.p05, m.unit),
                high=format_value(s.p95, m.unit),
                n=s.n,
            )
        )
    if s.ci_low is None or s.ci_high is None or s.median == 0:
        return ""
    half = max(s.median - s.ci_low, s.ci_high - s.median) / abs(s.median) * 100.0
    text = render(
        T(
            "report.ci_spread",
            half=half,
            n=s.n,
            cv=s.cv_pct or 0.0,
            coverage=(s.ci_coverage or 0.0) * 100,
        )
    )
    return text + (" " + render(T("report.unstable")) if s.unstable else "")


def spread_short(m: Metric) -> tuple[str, str]:
    """The spread in a few characters for a table cell, and the full sentence for its tooltip."""
    s = m.summary
    full = metric_spread(m)
    if s.n < 2:
        return render(T("report.one_sample")), full
    if s.series:
        return render(T("report.series_short", n=s.n)), full
    if s.ci_low is None or s.ci_high is None or s.median == 0:
        return "", full
    half = max(s.median - s.ci_low, s.ci_high - s.median) / abs(s.median) * 100.0
    return f"±{half:.1f}%", full


def sorted_findings(findings: Sequence[Finding]) -> list[Finding]:
    return sorted(findings, key=lambda f: (SEVERITY_ORDER[f.severity], f.area, f.id))


def cell(value: Any) -> str:
    """A table cell from an info value: texts translated, numbers rounded, lists joined."""
    if value is None:
        return "—"
    if isinstance(value, Text):
        return render(value)
    if isinstance(value, bool):
        return render(T("common.yes" if value else "common.no"))
    if isinstance(value, float):
        return f"{value:,.2f}".replace(",", " ")
    if isinstance(value, list | tuple):
        return ", ".join(cell(v) for v in value)
    return str(value)


def esc(text: object) -> str:
    return html.escape(str(text))


SEVERITY_MARK = {Severity.CRITICAL: "!", Severity.WARNING: "!", Severity.INFO: "i", None: "✓"}


def severity_mark(severity: Severity) -> str:
    """The icon of a severity alone, its word kept for screen readers and as a tooltip."""
    word = esc(severity_label(severity))
    return (
        f'<span class="sev sev-{severity.value}" title="{word}"><i aria-hidden="true">'
        f'{SEVERITY_MARK[severity]}</i><span class="sr">{word}</span></span>'
    )


def severity_icon(severity: Severity | None, text: str = "") -> str:
    """Icon and word of a severity (None = nothing wrong): colour never speaks alone."""
    name = severity.value if severity else "none"
    if severity and text:
        word = f"{esc(text)} {esc(severity_label(severity)).lower()}"
    else:
        word = esc(text or (severity_label(severity) if severity else ""))
    return f'<span class="sev sev-{name}"><i aria-hidden="true">{SEVERITY_MARK[severity]}</i>{word}</span>'


CHIP_MARK = {
    "good": "✓", "warn": "!", "crit": "!", "info": "i", "mut": "·", "ref": "★", "up": "▲",
    "down": "▼",
}  # fmt: skip


def chip(text: str, kind: str = "mut", tip: str = "") -> str:
    """A small labelled badge: an icon and a word, so the colour never speaks alone. `kind` is
    one of CHIP_MARK; `text` and `tip` are plain text."""
    title = f' title="{esc(tip)}"' if tip else ""
    return (
        f'<span class="chip chip-{kind}"{title}><i aria-hidden="true">{CHIP_MARK[kind]}</i>'
        f"{esc(text)}</span>"
    )


def fold(summary: str, body: str, css: str = "") -> str:
    """Details the reader opens when needed (closed by default, open when printed).
    `summary` and `body` are already-escaped HTML."""
    cls = f' class="{css}"' if css else ""
    return f"<details{cls}><summary>{summary}</summary><div>{body}</div></details>"


def kv_grid(items: Sequence[tuple[str, str]]) -> str:
    """Label/value pairs as a compact grid; plain text in, escaped here."""
    cells = "".join(f"<div><dt>{esc(k)}</dt><dd>{esc(v)}</dd></div>" for k, v in items)
    return f'<dl class="kv">{cells}</dl>'


def page(title: str, body: str) -> str:
    return (
        f'<!doctype html><html lang="{current()}"><head><meta charset="utf-8">'
        f'<meta name="viewport" content="width=device-width, initial-scale=1">'
        f"<title>{esc(title)}</title><style>{CSS}</style></head><body>{body}</body></html>"
    )


def html_table(
    headers: Sequence[str], rows: Sequence[Sequence[str]], num_cols: Sequence[int] = ()
) -> str:
    """Headers and cells are already-escaped HTML."""
    head = "".join(f"<th>{h}</th>" for h in headers)
    body = "".join(
        "<tr>"
        + "".join(
            f'<td class="num">{c}</td>' if i in num_cols else f"<td>{c}</td>"
            for i, c in enumerate(row)
        )
        + "</tr>"
        for row in rows
    )
    table = f"<table><thead><tr>{head}</tr></thead><tbody>{body}</tbody></table>"
    return f'<div class="scroll">{table}</div>'  # wide tables scroll, the page does not


def md_table(headers: Sequence[str], rows: Sequence[Sequence[str]]) -> str:
    def clean(c: str) -> str:
        return c.replace("|", "\\|").replace("\n", " ")

    lines = ["| " + " | ".join(headers) + " |", "|" + "---|" * len(headers)]
    lines += ["| " + " | ".join(clean(c) for c in row) + " |" for row in rows]
    return "\n".join(lines)
