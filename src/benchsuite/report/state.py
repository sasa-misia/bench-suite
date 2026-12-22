"""Was the PC in the same state in two runs? The control measure (core/control.py) and the power
mode, recorded before every test, tell a change of the PC from a change of its state."""

from __future__ import annotations

import statistics
from collections.abc import Mapping, Sequence
from typing import Any

from benchsuite.core.conditions import was_too_busy
from benchsuite.core.i18n import T, Text
from benchsuite.core.results import RunRecord
from benchsuite.parameters.stats import CONTROL_MIN_TESTS, CONTROL_SHIFT_PCT
from benchsuite.report.blocks import esc, tr
from benchsuite.report.peers import pc_key

CONTROLS = ("control_1t_ms", "control_nt_ms")


def _number(conditions: Mapping[str, Any], key: str) -> float | None:
    value = conditions.get(key)  # from run.json, which is untrusted
    if isinstance(value, bool) or not isinstance(value, int | float) or value <= 0:
        return None
    return float(value)


def shift_pct(ref: RunRecord, cand: RunRecord) -> float | None:
    """How much faster (+) or slower (-) the fixed work ran in `cand`: the median over the tests
    of both runs that were not too busy, one thread or all of them, whichever moved more. None for
    two different PCs, too few tests, or runs without the measure (before 0.3.0)."""
    key = pc_key([ref, cand])
    if key(ref) != key(cand):
        return None
    shifts = []
    for control in CONTROLS:
        ratios = [
            a / b
            for r in ref.results
            if (other := cand.result(r.bench_id)) is not None
            and not was_too_busy(r.conditions)
            and not was_too_busy(other.conditions)
            and (a := _number(r.conditions, control)) is not None
            and (b := _number(other.conditions, control)) is not None
        ]
        if len(ratios) >= CONTROL_MIN_TESTS:
            shifts.append((statistics.median(ratios) - 1) * 100)
    return max(shifts, key=abs, default=None)


def power_mode(record: RunRecord) -> str | None:
    """The mode of the run; `mixed` when it changed on the way, None when not recorded."""
    modes = {m for r in record.results if isinstance(m := r.conditions.get("power_mode"), str)}
    if not modes:
        return None
    return modes.pop() if len(modes) == 1 else "mixed"


def notes(ref: RunRecord, cand: RunRecord) -> list[Text]:
    """What makes the state of the two runs different, each in a sentence."""
    out = []
    shift = shift_pct(ref, cand)
    if shift is not None and abs(shift) >= CONTROL_SHIFT_PCT:
        out.append(
            T("state.shift_faster", pct=shift) if shift > 0 else T("state.shift_slower", pct=-shift)
        )
    a, b = power_mode(ref), power_mode(cand)
    if a is not None and b is not None and a != b:
        out.append(T("state.power_mode_differs", ref=mode_name(a), cand=mode_name(b)))
    return out


def notes_html(items: Sequence[Text]) -> str:
    return "".join(f'<p class="state-note small">{esc(tr(n))}</p>' for n in items)


KNOWN_MODES = (
    "best_performance",
    "balanced",
    "best_efficiency",
    "high_performance_plan",
    "power_saver_plan",
    "mixed",
)


def mode_name(mode: str) -> Text | str:
    """Its name, or the system's own (a firmware profile, a maker's mode) as it is."""
    return T(f"state.power_mode.{mode}") if mode in KNOWN_MODES else mode
