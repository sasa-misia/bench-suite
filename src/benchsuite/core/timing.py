"""Timing helpers shared by benchmarks: multi-stage repetitions, timed calls, peak memory."""

from __future__ import annotations

import gc
import threading
import time
from collections.abc import Callable, Mapping
from types import TracebackType

import psutil

from benchsuite.core.context import Context

StageTimes = Mapping[str, float]


def repeat_stages(
    ctx: Context, one_pass: Callable[[], StageTimes], runs: int, warmup: int = 1
) -> dict[str, list[float]]:
    """Like `Context.repeat`, for a pass that times several stages: {stage: [seconds...]}."""
    if runs < 1:
        raise ValueError("runs must be >= 1")
    for _ in range(warmup):
        one_pass()
    out: dict[str, list[float]] = {}
    for i in range(runs):
        gc.collect()
        times = one_pass()
        ctx.log.debug("pass %d/%d = %s", i + 1, runs, dict(times))
        for stage, seconds in times.items():
            out.setdefault(stage, []).append(seconds)
    return out


def timed(fn: Callable[[], object]) -> float:
    """Seconds taken by `fn()` (its result is discarded)."""
    start = time.perf_counter()
    fn()
    return time.perf_counter() - start


class PeakRss:
    """Samples this process's resident set size in a background thread; `peak_delta_bytes` is
    the highest RSS seen minus the RSS when sampling started (portable: psutil on every OS)."""

    def __init__(self, period_s: float) -> None:
        self._period_s = period_s
        self._process = psutil.Process()
        self._stop = threading.Event()
        self._thread = threading.Thread(target=self._loop, daemon=True)
        self._baseline = 0
        self._peak = 0

    def _loop(self) -> None:
        while not self._stop.wait(self._period_s):
            self._peak = max(self._peak, int(self._process.memory_info().rss))

    def __enter__(self) -> PeakRss:
        self._baseline = int(self._process.memory_info().rss)
        self._peak = self._baseline
        self._thread.start()
        return self

    def __exit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        tb: TracebackType | None,
    ) -> None:
        self._stop.set()
        self._thread.join()
        self._peak = max(self._peak, int(self._process.memory_info().rss))

    @property
    def peak_delta_bytes(self) -> int:
        return self._peak - self._baseline
