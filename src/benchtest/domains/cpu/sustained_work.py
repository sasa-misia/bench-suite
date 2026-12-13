"""Worker process of cpu.sustained: FP64 matmul in a loop on one BLAS thread, counting the
completed products in a shared array the parent samples every second."""

from __future__ import annotations

from typing import Any

import numpy as np
from threadpoolctl import threadpool_limits


def worker(index: int, n: int, seed: int, counters: Any, stop: Any) -> None:
    """Run until `stop.value` is set. `counters` is a shared int64 array, `stop` a shared byte."""
    with threadpool_limits(limits=1, user_api="blas"):
        rng = np.random.default_rng(seed + index)
        a = rng.standard_normal((n, n))
        b = rng.standard_normal((n, n))
        out = np.empty_like(a)
        while not stop.value:
            np.matmul(a, b, out=out)
            counters[index] += 1
