"""Pure logic of memory.latency: parse the MemProbe JSON and read cache/DRAM latencies off the
ladder using the cache sizes the OS reports for the measured core."""

from __future__ import annotations

import math
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Any

KB = 1024
DATA_TYPES = ("data", "unified")  # instruction caches do not hold the chain


class ProbeFormatError(ValueError):
    pass


@dataclass(frozen=True)
class Point:
    bytes: int
    ns: tuple[float, ...]


@dataclass(frozen=True)
class ProbeResult:
    version: int
    node_bytes: int
    read_buffer_mb: int  # MB = 10^6 bytes in both probes
    ladder: tuple[Point, ...]
    cache_bytes: Mapping[int, int]  # level -> size of the data/unified cache of the measured core
    read_1t: tuple[float, ...]
    read_nt: tuple[float, ...]
    threads_nt: int
    cpu: Mapping[str, Any]
    caches: tuple[Mapping[str, Any], ...]
    # Asked by the C probe for itself: {"given": "high", "normal" or "nice N", "error": why}. None: not asked.
    priority: Mapping[str, Any] | None = None


def _floats(values: Any, what: str) -> tuple[float, ...]:
    if not isinstance(values, list) or not values:
        raise ProbeFormatError(f"MemProbe: {what} is not a non-empty list")
    out = tuple(float(v) for v in values)
    if not all(math.isfinite(v) and v > 0 for v in out):
        # A latency or bandwidth of 0 (or NaN) means the probe did not measure: never a value.
        raise ProbeFormatError(f"MemProbe: {what} has non-positive or non-finite values: {out}")
    return out


def parse(doc: Any) -> ProbeResult:
    if not isinstance(doc, dict) or doc.get("probe") != "MemProbe":
        raise ProbeFormatError("not a MemProbe document")
    try:
        ladder = tuple(Point(int(p["bytes"]), _floats(p["ns"], "ladder ns")) for p in doc["ladder"])
        caches = tuple(doc["caches"])
        bw = doc["read_bw"]
        sizes = {int(c["level"]): int(c["size_kb"]) * KB for c in caches if c["type"] in DATA_TYPES}
        return ProbeResult(
            version=int(doc["version"]),
            node_bytes=int(doc["node_bytes"]),
            read_buffer_mb=int(bw["buffer_mb"]),
            ladder=ladder,
            cache_bytes=sizes,
            read_1t=_floats(bw["gbs_1t"], "gbs_1t"),
            read_nt=_floats(bw["gbs_nt"], "gbs_nt"),
            threads_nt=int(bw["threads_nt"]),
            cpu=dict(doc["cpu"]),
            caches=caches,
            priority=dict(doc["priority"]) if "priority" in doc else None,
        )
    except (KeyError, TypeError) as exc:
        raise ProbeFormatError(f"MemProbe JSON missing field: {exc}") from exc


def _largest_within(ladder: Sequence[Point], low: int, high: float) -> Point | None:
    inside = [p for p in ladder if low < p.bytes <= high]
    return max(inside, key=lambda p: p.bytes) if inside else None


def pick_levels(
    ladder: Sequence[Point],
    cache_bytes: Mapping[int, int],
    fit_pct: Mapping[int, float],
    dram_multiple: float,
    midpoint_from_level: int,
) -> dict[str, Point]:
    """Ladder point of each level: the largest size above the previous level's size and within
    `fit_pct[level]`% of that cache. From `midpoint_from_level` on, the bound is the geometric
    midpoint between the previous level's size and that share, away from both the previous
    level and the edge where the level stops holding the set. DRAM: the largest size, if at
    least `dram_multiple` x the LLC."""
    picked: dict[str, Point] = {}
    previous = 0
    for level in sorted(cache_bytes):
        size = cache_bytes[level]
        if level not in fit_pct:
            continue
        bound = size * fit_pct[level] / 100
        if level >= midpoint_from_level and previous > 0:
            bound = math.sqrt(previous * bound)
        point = _largest_within(ladder, previous, bound)
        if point is not None:
            picked[f"l{level}"] = point
        previous = size
    if ladder and cache_bytes:
        largest = max(ladder, key=lambda p: p.bytes)
        if largest.bytes >= max(cache_bytes.values()) * dram_multiple:
            picked["dram"] = largest
    return picked
