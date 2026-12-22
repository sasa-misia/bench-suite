"""Who each PC is, at a glance: name, main hardware, how the run went and its worst problems.

The run report and the comparison show every PC with the same card, read from its `run.json`
only: what a run did not record stays absent and is said so, never filled in.
"""

from __future__ import annotations

import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Any

from benchsuite.core.conditions import was_in_standby
from benchsuite.core.i18n import T, Text
from benchsuite.core.model import Severity, Status
from benchsuite.core.results import RunRecord
from benchsuite.core.units import format_value
from benchsuite.parameters.report import PC_TOP_PROBLEMS
from benchsuite.report.blocks import (
    SEVERITY_ORDER,
    chip,
    esc,
    md_table,
    severity_icon,
    severity_mark,
    sorted_findings,
    tr,
)
from benchsuite.report.guides import applied
from benchsuite.report.score import Scores
from benchsuite.report.state import mode_name, power_mode

# Trademark marks and the core count the name repeats: noise in a card. Nothing else is cut.
_NOISE = re.compile(r"\((?:R|TM|C)\)|\s+\d+-Core Processor|\s+Processor$", re.IGNORECASE)


def short_hw(name: str) -> str:
    """A hardware name without trademark marks: "Intel(R) Core(TM) i7" → "Intel Core i7"."""
    return re.sub(r"\s{2,}", " ", _NOISE.sub("", name)).strip()


@dataclass(frozen=True)
class PcSummary:
    """One run of one PC, as its card shows it. None = the run did not record it."""

    host: str
    run: str  # the label, else the run id
    started: str  # "YYYY-MM-DD HH:MM"
    level: str
    computer: str | None
    cpu: str | None
    gpu: str | None
    ram: str | None
    os: str | None
    power: str | None  # "ac", "battery", "mixed" (part of the tests on battery), None
    power_mode: str | None  # the one set in the system settings, "mixed" when it changed
    powered: int  # tests whose power source was recorded
    busy: int  # tests started while other programs used the CPU
    measured: int  # tests whose load before the start was recorded
    standby: int  # tests during which the PC went to standby
    tests: int
    ok: int  # tests that completed (not skipped, unsupported or failed)
    failed: int
    counts: Mapping[Severity, int]
    top: tuple[tuple[Severity, str], ...]  # the worst problems: severity and short title


def _number(value: Any) -> float | None:
    """A number read from run.json, which is untrusted: anything else stays absent."""
    if isinstance(value, bool) or not isinstance(value, int | float) or value <= 0:
        return None
    return float(value)


def _ram(summary: Mapping[str, Any]) -> str | None:
    gb = _number(summary.get("ram_gb"))
    if gb is None:
        return None
    parts = [format_value(gb, "GB")]
    modules = _number(summary.get("ram_modules"))
    raw = summary.get("ram_mts")
    speeds = [v for s in raw if (v := _number(s))] if isinstance(raw, list) else []
    speed = "/".join(format_value(s, "MT/s") for s in speeds)
    if modules and speed:
        parts.append(f"{modules:.0f} × {speed}")
    elif modules:
        parts.append(tr(T("pc.modules", count=int(modules))))
    elif speed:
        parts.append(speed)
    return " · ".join(parts)


def _text(value: Any) -> str | None:
    return short_hw(value) or None if isinstance(value, str) else None


def _gpus(value: Any) -> str | None:
    names = [n for g in value if (n := _text(g))] if isinstance(value, list) else []
    return ", ".join(names) or None


def _power(record: RunRecord) -> str | None:
    """From the tests that recorded it (`on_battery`; None = no battery, or the system does
    not say): a run with no record says nothing."""
    states = {r.conditions.get("on_battery") for r in record.results} - {None}
    if not states:
        return None
    if states == {True}:
        return "battery"
    return "ac" if states == {False} else "mixed"


def _top(record: RunRecord) -> tuple[tuple[Severity, str], ...]:
    """Problems worth fixing (not notes): one line per guide, then findings without one."""
    groups = applied(record)
    answered = [f for g in groups for f in g.findings]
    lines = [(g.severity, g.guide.part("title")) for g in groups if g.severity is not Severity.INFO]
    lines += [
        (f.severity, tr(f.message))
        for f in sorted_findings(record.findings)
        if f.severity is not Severity.INFO and f not in answered
    ]
    lines.sort(key=lambda line: SEVERITY_ORDER[line[0]])
    return tuple(lines[:PC_TOP_PROBLEMS])


def summary(record: RunRecord) -> PcSummary:
    hw: Mapping[str, Any] = record.machine.get("summary") or {}
    os_name = " ".join(x for x in (hw.get("os"), hw.get("os_build")) if isinstance(x, str))
    results = record.results
    findings = record.findings
    return PcSummary(
        host=record.meta.host,
        run=record.meta.label or record.meta.run_id,
        started=record.meta.started_at[:16].replace("T", " "),
        level=record.meta.level,
        computer=_text(hw.get("computer")),
        cpu=_text(hw.get("cpu")),
        gpu=_gpus(hw.get("gpus")),
        ram=_ram(hw),
        os=short_hw(os_name).removeprefix("Microsoft ") or None,
        power=_power(record),
        power_mode=power_mode(record),
        powered=sum(1 for r in results if r.conditions.get("on_battery") is not None),
        busy=sum(1 for r in results if r.conditions.get("quiet") is False),
        measured=sum(1 for r in results if r.conditions.get("quiet") is not None),
        standby=sum(1 for r in results if was_in_standby(r.conditions)),
        tests=len(results),
        ok=sum(1 for r in results if r.status == Status.OK),
        failed=sum(1 for r in results if r.status == Status.FAILED),
        counts={s: sum(1 for f in findings if f.severity == s) for s in SEVERITY_ORDER},
        top=_top(record),
    )


def hardware(s: PcSummary) -> list[tuple[str, str]]:
    """The lines of the hardware a card shows; what the run did not record is left out."""
    lines = [
        (tr(T("report.computer")), s.computer),
        (tr(T("pc.col.cpu")), s.cpu),
        (tr(T("pc.col.gpu")), s.gpu),
        (tr(T("pc.col.ram")), s.ram),
        (tr(T("report.os")), s.os),
    ]
    return [(k, v) for k, v in lines if v]


def condition_chips(s: PcSummary) -> list[str]:
    """How the run went: power, load, standby, failed tests. HTML chips. A state recorded by
    only some tests says how many: one quiet test does not make a quiet run."""
    part = s.powered < s.tests
    if s.power == "ac" and part:
        power = chip(tr(T("pc.power.ac_part", count=s.powered, total=s.tests)), "good")
    else:
        power = {
            "ac": chip(tr(T("pc.power.ac")), "good"),
            "battery": chip(tr(T("pc.power.battery")), "warn", tr(T("pc.power.battery_tip"))),
            "mixed": chip(tr(T("pc.power.mixed")), "warn", tr(T("pc.power.battery_tip"))),
            None: chip(tr(T("pc.power.unknown")), "mut", tr(T("pc.power.unknown_tip"))),
        }[s.power]
    chips = [power]
    if s.power_mode is not None:
        chips.append(chip(tr(T("state.mode_chip", mode=mode_name(s.power_mode)))))
    if s.busy:
        text = tr(T("pc.busy", count=s.busy, total=s.measured))
        chips.append(chip(text, "warn", tr(T("pc.busy_tip"))))
    elif s.measured == s.tests and s.measured:
        chips.append(chip(tr(T("pc.quiet")), "good"))
    elif s.measured:
        chips.append(chip(tr(T("pc.quiet_part", count=s.measured, total=s.tests)), "good"))
    if s.standby:
        chips.append(chip(tr(T("pc.standby", count=s.standby)), "warn"))
    if s.failed:
        chips.append(chip(tr(T("pc.failed", count=s.failed, total=s.tests)), "crit"))
    return chips


def problem_lines(s: PcSummary) -> str:
    """Counts of problems and the worst ones, as a short list."""
    serious = [x for x in (Severity.CRITICAL, Severity.WARNING) if s.counts[x]]
    counts = "".join(severity_icon(x, str(s.counts[x])) for x in serious)
    if not serious:
        counts = severity_icon(None, tr(T("dashboard.nothing_serious")))
    notes = s.counts[Severity.INFO]
    extra = f' <span class="mut small">{esc(tr(T("dashboard.notes", count=notes)))}</span>'
    items = "".join(f"<li>{severity_mark(sev)}{esc(text)}</li>" for sev, text in s.top)
    listed = f'<ul class="top">{items}</ul>' if items else ""
    return f'<div class="pc-problems"><div>{counts}{extra if notes else ""}</div>{listed}</div>'


def coverage(score: Scores) -> Text:
    """How many tests a score rests on."""
    return T("matrix.coverage", used=score.tests, total=score.tests_total)


def score_block(score: Scores | None, why_no_score: str) -> str:
    """The overall score of a card; `why_no_score` (plain text) when there is none."""
    label = f'<span class="mut small">{esc(tr(T("dashboard.score")))}</span>'
    if score is not None and score.overall is not None:
        cover = esc(tr(coverage(score)))
        return (
            f'<div class="pc-score">{label}<span class="big">{score.overall:.0f}</span>'
            f'<span class="small mut">{cover}</span></div>'
        )
    return (
        f'<div class="pc-score">{label}<span class="big mut">—</span>'
        f'<span class="small mut">{esc(why_no_score)}</span></div>'
    )


def card(s: PcSummary, top: str, badges: Sequence[str], anchor: str) -> str:
    """The card of one PC; `top`: HTML shown under its name (its score, in a comparison)."""
    rows = "".join(f"<dt>{esc(k)}</dt><dd>{esc(v)}</dd>" for k, v in hardware(s))
    none = f'<p class="mut small">{esc(tr(T("pc.no_hw")))}</p>'
    hw = f'<dl class="hw">{rows}</dl>' if rows else none
    when = f"{s.run} · {tr(T(f'level.{s.level}'))} · {s.started}"
    worst = next((x.value for x in (Severity.CRITICAL, Severity.WARNING) if s.counts[x]), "none")
    return (
        f'<article class="card pc edge-{worst}" id="{anchor}"><header class="pc-head"><div>'
        f'<h3>{esc(s.host)}</h3><span class="mut small">{esc(when)}</span></div>'
        f'<div class="badges">{"".join(badges)}</div></header>{top}{hw}'
        f'<div class="chips">{"".join(condition_chips(s))}</div>{problem_lines(s)}</article>'
    )


def markdown(items: Sequence[tuple[PcSummary, Scores | None]]) -> str:
    """The same cards as one table, a row per PC."""
    headers = [
        tr(T(f"pc.col.{c}"))
        for c in ("pc", "cpu", "gpu", "ram", "power", "busy", "score", "problems")
    ]
    power = {
        "ac": "pc.power.ac", "battery": "pc.power.battery", "mixed": "pc.power.mixed",
        None: "pc.power.unknown",
    }  # fmt: skip
    rows = []
    for s, sc in items:
        busy = f"{s.busy}/{s.measured}" if s.measured else "—"
        score = "—"
        if sc is not None and sc.overall is not None:
            score = f"{sc.overall:.0f} ({sc.tests}/{sc.tests_total})"
        problems = "; ".join(text for _, text in s.top) or tr(T("dashboard.nothing_serious"))
        rows.append(
            [
                f"{s.host} ({s.run})", s.cpu or "—", s.gpu or "—", s.ram or "—",
                tr(T(power[s.power])), busy, score, problems,
            ]
        )  # fmt: skip
    return md_table(headers, rows)
