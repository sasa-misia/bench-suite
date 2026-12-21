"""Units registry: one id and one display format per unit (pillar 2).

Every metric declares a unit from this table; an unknown unit is a programming error. Decimal
prefixes (MB = 10^6 bytes) follow the convention of storage and network vendors; GiB-based
quantities are named explicitly. The displayed label is the catalog entry `unit.<id>`
(translated: "samples/min" reads "campioni/min" in Italian).
"""

from __future__ import annotations

from dataclasses import dataclass

from benchsuite.core.i18n import T, render


@dataclass(frozen=True)
class Unit:
    id: str
    decimals: int
    meaning: str


_UNITS: dict[str, Unit] = {
    u.id: u
    for u in (
        Unit("s", 2, "seconds"),
        Unit("ms", 3, "milliseconds"),
        Unit("us", 1, "microseconds"),
        Unit("ns", 1, "nanoseconds"),
        Unit("MB/s", 0, "10^6 bytes per second"),
        Unit("GB/s", 2, "10^9 bytes per second"),
        Unit("Mbit/s", 1, "10^6 bits per second"),
        Unit("IOPS", 0, "I/O operations per second"),
        Unit("ops/s", 0, "operations per second"),
        Unit("files/s", 0, "files per second"),
        Unit("GFLOPS", 1, "10^9 floating point operations per second"),
        Unit("MIPS", 0, "7-Zip rating: million instructions per second"),
        Unit("fps", 1, "frames per second"),
        Unit("tok/s", 1, "tokens per second"),
        Unit("samples/min", 1, "Blender Open Data score: samples per minute"),
        Unit("x", 2, "ratio (multiplier)"),
        Unit("%", 1, "percent"),
        Unit("count", 0, "count"),
        Unit("days", 1, "days"),
        Unit("per_min", 1, "events per minute"),
        Unit("per_1k", 1, "events per 1000 occurrences (e.g. stutters per 1000 frames)"),
        Unit("MHz", 0, "megahertz"),
        Unit("MT/s", 0, "10^6 transfers per second (memory speed)"),
        Unit("C", 1, "degrees Celsius"),
        Unit("chains", 0, "parallel DSP chains sustained in real time"),
        Unit("samples", 0, "audio sample frames"),
        Unit("GB", 1, "10^9 bytes"),
        Unit("MB", 0, "10^6 bytes"),
        Unit("rows/s", 0, "rows (records, samples) processed per second"),
    )
}


def check_unit(unit_id: str) -> Unit:
    try:
        return _UNITS[unit_id]
    except KeyError:
        raise ValueError(f"unknown unit {unit_id!r}: add it to benchsuite.core.units") from None


def format_value(value: float, unit_id: str) -> str:
    unit = check_unit(unit_id)
    text = f"{value:,.{unit.decimals}f}".replace(",", " ")
    return f"{text} {render(T(f'unit.{unit.id}'))}".rstrip()


def unit_ids() -> tuple[str, ...]:
    return tuple(_UNITS)
