"""STREAM kernels (copy, scale, add, triad) on numpy arrays in shared memory, run by a team of
worker processes on disjoint slices (like STREAM's OpenMP threads, without the Python GIL:
the blocked triad makes many short numpy calls that threads would serialise on the GIL)."""

from __future__ import annotations

import itertools
import multiprocessing
import time
from multiprocessing.process import BaseProcess
from multiprocessing.shared_memory import SharedMemory
from typing import Any

import numpy as np

from benchsuite.core import scheduling
from benchsuite.parameters.memory import STREAM_ARRAY_COUNT

KERNELS = ("copy", "scale", "add", "triad")
QUIT = -1
ITEM_BYTES = np.dtype(np.float64).itemsize
ARRAY_COUNT = STREAM_ARRAY_COUNT  # a, b, c
Array = np.ndarray[Any, np.dtype[np.float64]]


def _views(buf: Any, elements: int) -> tuple[Array, Array, Array]:
    whole: Array = np.ndarray((ARRAY_COUNT, elements), dtype=np.float64, buffer=buf)
    return whole[0], whole[1], whole[2]


def run_kernel(
    name: str, arrays: tuple[Array, Array, Array], q: float, tmp: Array, lo: int, hi: int
) -> None:
    """One pass of a STREAM kernel on elements [lo, hi). The triad is computed in blocks of
    len(tmp) so the temporary q*c stays in cache and DRAM sees only the 3 arrays STREAM counts
    (numpy has no fused multiply-add ufunc)."""
    a, b, c = arrays
    if name == "copy":
        np.copyto(c[lo:hi], a[lo:hi])
    elif name == "scale":
        np.multiply(c[lo:hi], q, out=b[lo:hi])
    elif name == "add":
        np.add(a[lo:hi], b[lo:hi], out=c[lo:hi])
    elif name == "triad":
        block = tmp.size
        for i in range(lo, hi, block):
            j = min(i + block, hi)
            part = tmp[: j - i]
            np.multiply(c[i:j], q, out=part)
            np.add(b[i:j], part, out=a[i:j])
    else:
        raise ValueError(f"unknown STREAM kernel {name!r}")


class Arrays:
    """STREAM's three arrays in one shared-memory block, initialised like stream.c."""

    def __init__(self, elements: int, scalar: float, triad_block: int) -> None:
        self.elements = elements
        self.scalar = scalar
        self.block = triad_block
        self.shm = SharedMemory(create=True, size=ARRAY_COUNT * elements * ITEM_BYTES)
        self.a, self.b, self.c = _views(self.shm.buf, elements)
        self.reset()

    def reset(self) -> None:
        self.a.fill(1.0)
        self.b.fill(2.0)
        self.c.fill(0.0)

    def check(self) -> None:
        """After `reset` and any number of copy, then scale, add, triad passes the values are:
        c = a, b = q*c, c = a + b, a = b + q*c. A mismatch means a slice was skipped."""
        q = self.scalar
        b_val = q * 1.0
        c_val = 1.0 + b_val
        a_val = b_val + q * c_val
        for name, arr, want in (("a", self.a, a_val), ("b", self.b, b_val), ("c", self.c, c_val)):
            if not bool(np.all(arr == want)):
                raise RuntimeError(f"STREAM validation failed: array {name} != {want}")

    def close(self) -> None:
        del self.a, self.b, self.c  # views must go before the mapping is closed
        self.shm.close()
        self.shm.unlink()


def slices(elements: int, parts: int) -> list[tuple[int, int]]:
    """Split [0, elements) into `parts` contiguous ranges of nearly equal size."""
    if parts < 1 or elements < parts:
        raise ValueError(f"cannot split {elements} elements into {parts} parts")
    return list(itertools.pairwise(elements * i // parts for i in range(parts + 1)))


def _worker(
    shm_name: str,
    elements: int,
    scalar: float,
    block: int,
    span: tuple[int, int],
    slot: int,
    sync: tuple[Any, Any, Any, Any, Any],
    timeout_s: float,
) -> None:
    """Worker process: wait for a command, run the kernel on its span and record when it
    started and ended in `stamps[2 * slot]` / `stamps[2 * slot + 1]`, report, repeat."""
    command, error, go, done, stamps = sync
    shm = SharedMemory(name=shm_name)
    try:
        arrays = _views(shm.buf, elements)
        tmp: Array = np.empty(block)
        while True:
            go.wait(timeout_s)
            if command.value == QUIT:
                break
            try:
                stamps[2 * slot] = time.perf_counter()
                run_kernel(KERNELS[command.value], arrays, scalar, tmp, *span)
                stamps[2 * slot + 1] = time.perf_counter()
            except Exception:
                error.value = 1  # the parent raises; the traceback goes to stderr
                raise
            finally:
                done.wait(timeout_s)
        del arrays
    finally:
        shm.close()


def pass_seconds(stamps: list[float], window: tuple[float, float]) -> float:
    """Wall time of one parallel pass from per-worker [start, end, start, end, ...] stamps:
    latest end minus earliest start. Every stamp must lie inside `window`, the parent's own
    perf_counter readings before the start barrier and after the end barrier: otherwise the
    processes do not share one clock and the time would be meaningless."""
    starts, ends = stamps[0::2], stamps[1::2]
    if not starts or len(starts) != len(ends):
        raise RuntimeError(f"STREAM worker timestamps malformed: {stamps}")
    low, high = window
    if not all(low <= v <= high for v in stamps):
        raise RuntimeError(f"STREAM worker timestamps {stamps} outside the pass {window}")
    elapsed = max(ends) - min(starts)
    if elapsed <= 0:
        raise RuntimeError(f"STREAM pass has a non-positive duration: {stamps}")
    return elapsed


class Team:
    """`workers` processes, each bound to one slice; `time(kernel)` runs one timed pass.

    The pass is timed inside the workers, around the kernel only: from the earliest start to
    the latest end. Timing in the parent would add the wake-up of every process on the start
    barrier and the hand-back on the end barrier (tens to hundreds of microseconds per pass, more than
    1% of a pass on small arrays). perf_counter is a system-wide monotonic clock (QPC on
    Windows, CLOCK_MONOTONIC on Linux, mach_absolute_time on macOS), so stamps taken by
    different processes are comparable.
    """

    def __init__(self, arrays: Arrays, workers: int, timeout_s: float) -> None:
        ctx = multiprocessing.get_context("spawn")
        self._timeout = timeout_s
        self._go = ctx.Barrier(workers + 1)
        self._done = ctx.Barrier(workers + 1)
        self._command = ctx.RawValue("i", 0)
        self._error = ctx.RawValue("b", 0)
        self._stamps = ctx.RawArray("d", 2 * workers)  # start, end of each worker's last pass
        sync = (self._command, self._error, self._go, self._done, self._stamps)
        self._procs: list[BaseProcess] = []
        for slot, span in enumerate(slices(arrays.elements, workers)):
            args = (arrays.shm.name, arrays.elements, arrays.scalar, arrays.block, span, slot,
                    sync, timeout_s)  # fmt: skip
            proc = ctx.Process(target=_worker, args=args, daemon=True)
            proc.start()
            self._procs.append(proc)
        scheduling.adopt_workers("python")

    def time(self, name: str) -> float:
        """Seconds for all workers to run kernel `name` once on their slices."""
        self._command.value = KERNELS.index(name)
        before = time.perf_counter()
        self._go.wait(self._timeout)
        self._done.wait(self._timeout)
        after = time.perf_counter()
        if self._error.value:
            raise RuntimeError(f"STREAM {name} failed in a worker process (see stderr)")
        return pass_seconds(list(self._stamps), (before, after))

    def close(self) -> None:
        self._command.value = QUIT
        try:
            self._go.wait(self._timeout)
        finally:
            for proc in self._procs:
                proc.join(self._timeout)
                if proc.is_alive():
                    proc.terminate()
