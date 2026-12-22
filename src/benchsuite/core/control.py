"""Control measure: the same short CPU work before every benchmark, to see the state of the PC.

Its value is not a score. On the same PC it must not change from one run to the next: when it
does, the whole PC was in another state (power mode, heat, a background program) and the
differences of the benchmarks come at least in part from that, not from what the user changed.
Between different PCs it says nothing, and it is never used.
"""

from __future__ import annotations

import hashlib
import statistics
import time
from concurrent.futures import ThreadPoolExecutor

from benchsuite.parameters.core import CONTROL_BLOCK_BYTES, CONTROL_BLOCKS, CONTROL_REPEATS

MS_PER_S = 1000.0


def _work(block: bytes) -> None:
    for _ in range(CONTROL_BLOCKS):
        hashlib.sha256(block).digest()  # releases the GIL: threads really run in parallel


def _timed(pool: ThreadPoolExecutor, threads: int, block: bytes) -> float:
    start = time.perf_counter()
    for done in [pool.submit(_work, block) for _ in range(threads)]:
        done.result()
    return (time.perf_counter() - start) * MS_PER_S


def measure(logical_cpus: int) -> dict[str, float]:
    """Milliseconds of the fixed work on one thread and on every logical CPU at once: the median
    of CONTROL_REPEATS passes after a warm-up one (the CPU leaves its idle clock)."""
    block = bytes(CONTROL_BLOCK_BYTES)
    out = {}
    with ThreadPoolExecutor(logical_cpus) as pool:
        for key, threads in (("control_1t_ms", 1), ("control_nt_ms", logical_cpus)):
            _timed(pool, threads, block)
            passes = [_timed(pool, threads, block) for _ in range(CONTROL_REPEATS)]
            out[key] = round(statistics.median(passes), 2)
    return out
