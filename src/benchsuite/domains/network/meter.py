"""Thread-safe byte meter of a timed transfer, and the rate computation (pure, unit-tested)."""

from __future__ import annotations

import statistics
import threading
import time
from dataclasses import dataclass

from benchsuite.core.i18n import UserText
from benchsuite.parameters.network import BITS_PER_BYTE, MEGA


@dataclass(frozen=True)
class Transfer:
    mbit_s: float | None  # None when no byte arrived inside the measurement window
    total_bytes: int
    window_s: float
    loaded_rtts_ms: tuple[float, ...]
    loaded_failures: int
    errors: tuple[UserText, ...]  # exception texts (data) or catalog texts

    @property
    def loaded_median_ms(self) -> float | None:
        return statistics.median(self.loaded_rtts_ms) if self.loaded_rtts_ms else None


@dataclass(frozen=True)
class RunResult:
    idle_ms: float  # median idle TCP RTT measured right before the transfers
    down: Transfer
    up: Transfer


def window_rate(events: list[tuple[float, int]], start: float, end: float) -> float | None:
    """Mbit/s of the bytes time-stamped in [start, end] (seconds since the transfer began)."""
    if end <= start:
        return None
    inside = sum(n for t, n in events if start <= t <= end)
    if inside == 0:
        return None
    return inside * BITS_PER_BYTE / (end - start) / MEGA


class Meter:
    def __init__(self, seconds: float, max_bytes: int) -> None:
        self._seconds = seconds
        self._max_bytes = max_bytes
        self._lock = threading.Lock()
        self._events: list[tuple[float, int]] = []
        self._total = 0
        self._t0 = 0.0
        self._stopped_at: float | None = None

    def start(self) -> None:
        self._t0 = time.perf_counter()

    def elapsed(self) -> float:
        return time.perf_counter() - self._t0

    def done(self) -> bool:
        return self._stopped_at is not None or self.elapsed() >= self._seconds

    def add(self, nbytes: int) -> None:
        now = self.elapsed()
        with self._lock:
            self._events.append((now, nbytes))
            self._total += nbytes
            if self._total >= self._max_bytes and self._stopped_at is None:
                self._stopped_at = now  # data cap reached: end the window here

    def result(self, ramp_s: float, loaded: list[float | None], errors: list[UserText]) -> Transfer:
        with self._lock:
            events = list(self._events)
            total = self._total
        end = min(
            self._seconds, self._stopped_at if self._stopped_at is not None else self._seconds
        )
        ok = tuple(r for r in loaded if r is not None)
        return Transfer(
            mbit_s=window_rate(events, ramp_s, end),
            total_bytes=total,
            window_s=max(0.0, end - ramp_s),
            loaded_rtts_ms=ok,
            loaded_failures=len(loaded) - len(ok),
            errors=tuple(errors),
        )
