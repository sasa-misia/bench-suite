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


CSS = """
:root { color-scheme: light dark; --bg:#fff; --fg:#1d1d1f; --mut:#6b6b70; --line:#e3e3e8;
  --card:#f7f7f9; --crit:#c62828; --warn:#b26a00; --info:#1565c0; --ok:#2e7d32; --bad:#c62828; }
@media (prefers-color-scheme: dark) { :root { --bg:#141416; --fg:#ececf1; --mut:#9a9aa3;
  --line:#2c2c31; --card:#1c1c20; --crit:#ef5350; --warn:#ffb74d; --info:#64b5f6; --ok:#81c784;
  --bad:#ef5350; } }
body { font: 15px/1.5 system-ui, -apple-system, "Segoe UI", sans-serif; margin: 0 auto;
  max-width: 1180px; padding: 24px; background: var(--bg); color: var(--fg); }
h1 { font-size: 1.6rem; margin: 0 0 4px; }
h2 { margin-top: 2rem; border-bottom: 1px solid var(--line); padding-bottom: 4px; }
h3 { margin: 1.2rem 0 .3rem; font-size: 1.05rem; }
.mut { color: var(--mut); } .small { font-size: .85rem; }
table { border-collapse: collapse; width: 100%; margin: .4rem 0 1rem; font-size: .92rem; }
th, td { text-align: left; padding: 5px 8px; border-bottom: 1px solid var(--line);
  vertical-align: top; }
th { color: var(--mut); font-weight: 600; }
td.num { text-align: right; font-variant-numeric: tabular-nums; white-space: nowrap; }
.card { background: var(--card); border: 1px solid var(--line); border-radius: 8px;
  padding: 12px 16px; }
.grid { display: grid; grid-template-columns: repeat(auto-fit, minmax(240px, 1fr)); gap: 10px; }
.sev-critical { color: var(--crit); font-weight: 700; }
.sev-warning { color: var(--warn); font-weight: 700; }
.sev-info { color: var(--info); } .st-failed { color: var(--bad); font-weight: 700; }
.st-ok { color: var(--ok); } .better { color: var(--ok); } .worse { color: var(--bad); }
code { font-size: .85em; } details { margin: .2rem 0 .8rem; }
"""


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
    return f"<table><thead><tr>{head}</tr></thead><tbody>{body}</tbody></table>"


def md_table(headers: Sequence[str], rows: Sequence[Sequence[str]]) -> str:
    def clean(c: str) -> str:
        return c.replace("|", "\\|").replace("\n", " ")

    lines = ["| " + " | ".join(headers) + " |", "|" + "---|" * len(headers)]
    lines += ["| " + " | ".join(clean(c) for c in row) + " |" for row in rows]
    return "\n".join(lines)
