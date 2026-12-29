"""What a benchmark receives: level, options, platform, scratch and evidence folders, tools."""

from __future__ import annotations

import gc
import logging
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from pathlib import Path
from typing import TypeVar

from benchsuite.core.fetch import ToolStore
from benchsuite.core.gpus import GpuChoice
from benchsuite.core.i18n import UserText
from benchsuite.core.model import Level
from benchsuite.core.paths import BenchPaths
from benchsuite.core.platform import PlatformInfo

T = TypeVar("T")


@dataclass(frozen=True)
class Options:
    """User choices that change what is tested (CLI flags), shared by all benchmarks."""

    drives: tuple[
        str, ...
    ] = ()  # storage targets (drive letters or folders); () = the system drive
    gpu: str = ""  # part of a GPU's name, or "all"; "" = the main GPU (core/gpus.py)
    audio_device: str = ""  # sounddevice name/index; "" = default device
    audio_loopback: bool = False  # an output is cabled back to an input of the same interface
    game_process: str = ""  # process name for the PresentMon frame-time capture
    capture_seconds: float = 0.0  # 0 = the level's default
    yes: bool = False  # accept large downloads without asking
    offline: bool = False  # never download; benchmarks needing a missing tool are skipped

    def enabled(self, opt_in: str) -> bool:
        return bool(getattr(self, opt_in, False))


@dataclass
class Context:
    level: Level
    options: Options
    platform: PlatformInfo
    paths: BenchPaths
    tools: ToolStore
    work_dir: Path  # scratch space, deleted after the benchmark
    raw_dir: Path  # evidence kept in the run folder (tool outputs, curves)
    log: logging.Logger
    progress: Callable[[UserText], None] = field(default=print)
    # True when the user accepted the downloads this benchmark performs itself
    # (Benchmark.self_download_mb); such a benchmark must not download when False.
    downloads_approved: bool = False
    # The GPU to test; None when the PC has none, or its GPUs could not be listed: each tool
    # then uses the first GPU it finds itself.
    gpu: GpuChoice | None = None

    @property
    def gpu_only(self) -> bool:
        """A further GPU of `--gpu all`: the CPU part was measured with the main one."""
        return self.gpu is not None and self.gpu.extra

    def param(self, table: Mapping[str, T]) -> T:
        """Pick a per-level parameter: {"quick": …, "standard": …, "deep": …}."""
        try:
            return table[self.level.value]
        except KeyError:
            raise KeyError(f"parameter table has no value for level {self.level.value}") from None

    def repeat(self, sample: Callable[[], float], runs: int, warmup: int = 1) -> list[float]:
        """Run `sample` warmup + runs times; return the `runs` measured values.

        Warm-up runs absorb first-touch costs (page faults, JIT, disk cache, boost ramp) that
        are not what the benchmark measures. GC is collected between runs so a collection does
        not land inside a sample.
        """
        if runs < 1:
            raise ValueError("runs must be >= 1")
        for _ in range(warmup):
            sample()
        values: list[float] = []
        for i in range(runs):
            gc.collect()
            value = sample()
            self.log.debug("sample %d/%d = %s", i + 1, runs, value)
            values.append(value)
        return values
