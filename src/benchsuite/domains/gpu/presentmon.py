"""Parser of the PresentMon 2.x console CSV (one row per presented frame, times in ms).

Column names changed across versions, so each quantity lists its candidates in order of
preference (PresentMon 2.6 README "CSV columns"; 1.x names last). "NA" means not available.
The swap chain with the most frames is analysed (a game may also present a launcher/overlay).
Every dropped row is counted (other swap chains; NA, empty, non-numeric or <= 0 frame time):
the capture reports total vs used rows and is rejected when too many were dropped.
"""

from __future__ import annotations

import csv
import statistics
from collections import Counter
from collections.abc import Iterable
from dataclasses import dataclass
from pathlib import Path

from benchsuite.core.i18n import T
from benchsuite.parameters.gpu import PRESENTMON_MAX_DROPPED_PCT

# MsBetweenPresents: the classic frame time used by CapFrameX/FrameView; FrameTime and
# MsBetweenAppStart are the 2.x CPU-start based equivalents.
FRAME_TIME = ("MsBetweenPresents", "FrameTime", "MsBetweenAppStart")
DISPLAYED = ("MsBetweenDisplayChange", "DisplayedTime")
LATENCY = ("DisplayLatency", "MsUntilDisplayed")
PC_LATENCY = ("MsPCLatency", "MsAllInputToPhotonLatency", "MsClickToPhotonLatency")
GPU_BUSY = ("MsGPUBusy", "GPUBusy", "MsGPUActive")
CPU_BUSY = ("MsCPUBusy", "CPUBusy")
OPTIONAL = {
    "displayed_ms": DISPLAYED,
    "display_latency_ms": LATENCY,
    "pc_latency_ms": PC_LATENCY,
    "gpu_busy_ms": GPU_BUSY,
    "cpu_busy_ms": CPU_BUSY,
}


class PresentMonError(ValueError):
    """A capture that cannot describe the game; args[0] is the (translatable) reason."""


@dataclass(frozen=True)
class Capture:
    application: str
    runtime: str
    present_mode: str  # most frequent
    sync_interval: str
    frame_ms: tuple[float, ...]
    medians: dict[str, float]  # median of each optional column that has values
    frame_column: str
    rows_total: int
    rows_other_chains: int
    rows_invalid: int  # main swap chain, frame time NA/empty/non-numeric/<= 0

    @property
    def rows_used(self) -> int:
        return len(self.frame_ms)

    @property
    def dropped_pct(self) -> float:
        return (self.rows_total - self.rows_used) / self.rows_total * 100


def _column(header: Iterable[str], candidates: tuple[str, ...]) -> str | None:
    names = set(header)
    return next((c for c in candidates if c in names), None)


def _number(text: str | None) -> float | None:
    if text is None or text.strip() in ("", "NA"):
        return None
    try:
        return float(text)
    except ValueError:
        return None


def parse(path: Path, max_dropped_pct: float = PRESENTMON_MAX_DROPPED_PCT) -> Capture:
    with path.open(newline="", encoding="utf-8", errors="replace") as handle:
        all_rows = list(csv.DictReader(handle))
    if not all_rows:
        raise PresentMonError(T("gpu.presentmon.error.no_rows", file=path.name))
    header = all_rows[0].keys()
    frame_col = _column(header, FRAME_TIME)
    if frame_col is None:
        raise PresentMonError(
            T("gpu.presentmon.error.no_frame_column", file=path.name, columns=list(FRAME_TIME))
        )
    chains = Counter(r.get("SwapChainAddress", "") for r in all_rows)
    chain = chains.most_common(1)[0][0]
    rows = [r for r in all_rows if r.get("SwapChainAddress", "") == chain]
    frames = tuple(v for v in (_number(r.get(frame_col)) for r in rows) if v is not None and v > 0)
    if not frames:
        raise PresentMonError(T("gpu.presentmon.error.no_values", file=path.name, column=frame_col))
    total = len(all_rows)
    dropped_pct = (total - len(frames)) / total * 100
    if dropped_pct > max_dropped_pct:
        raise PresentMonError(
            T(
                "gpu.presentmon.error.too_many_dropped",
                file=path.name,
                dropped_pct=dropped_pct,
                used=len(frames),
                total=total,
                limit=max_dropped_pct,
            )
        )
    medians: dict[str, float] = {}
    for key, candidates in OPTIONAL.items():
        col = _column(header, candidates)
        values = [v for v in (_number(r.get(col)) for r in rows) if v is not None] if col else []
        if values:
            medians[key] = statistics.median(values)

    def most(col: str) -> str:
        found = Counter(r.get(col, "") for r in rows).most_common(1)
        return found[0][0] if found else ""

    return Capture(
        most("Application"),
        most("PresentRuntime"),
        most("PresentMode"),
        most("SyncInterval"),
        frames,
        medians,
        frame_col,
        rows_total=total,
        rows_other_chains=total - len(rows),
        rows_invalid=len(rows) - len(frames),
    )
