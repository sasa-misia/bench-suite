"""Domain model shared by every benchmark: levels, metrics, findings, results, tool specs.

One concept, one definition (pillar 3): every domain builds its output from these types, the
runner stores them, the report and the comparison read them. A value that was not measured is
absent — never 0 — and the reason is in `BenchResult.reason` or a `Finding`.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from enum import StrEnum
from typing import TYPE_CHECKING, Any

from benchsuite.core.i18n import T, Text, UserText
from benchsuite.core.stats import Summary, summarize
from benchsuite.core.units import check_unit

if TYPE_CHECKING:
    from benchsuite.core.context import Context
    from benchsuite.core.paths import BenchPaths


class Level(StrEnum):
    """Depth of a run. Each level includes the benchmarks of the levels below it."""

    QUICK = "quick"  # minutes, no large downloads: a health check
    STANDARD = "standard"  # ~20-40 min: the reference comparison between machines
    DEEP = "deep"  # an hour or more, large downloads (Blender, 8B LLM), long sustained loads

    @property
    def rank(self) -> int:
        return list(Level).index(self)

    def includes(self, other: Level) -> bool:
        return self.rank >= other.rank


class Status(StrEnum):
    OK = "ok"
    SKIPPED = "skipped"  # could run here, but a precondition was not met (download declined…)
    UNSUPPORTED = "unsupported"  # cannot run on this platform or hardware
    FAILED = "failed"  # started and broke: a bug or a broken machine, with the error attached


class Better(StrEnum):
    HIGHER = "higher"
    LOWER = "lower"
    INFO = "info"  # descriptive value, never scored


class Severity(StrEnum):
    INFO = "info"
    WARNING = "warning"
    CRITICAL = "critical"


PLATFORMS = frozenset({"windows", "linux", "darwin"})


@dataclass(frozen=True)
class Metric:
    """One measured quantity with its samples and their statistics."""

    key: str
    title: UserText
    unit: str
    better: Better
    samples: tuple[float, ...]
    summary: Summary
    note: UserText = ""

    @classmethod
    def of(
        cls,
        key: str,
        title: UserText,
        unit: str,
        better: Better,
        samples: list[float] | tuple[float, ...] | float,
        note: UserText = "",
        *,
        series: bool = False,
    ) -> Metric:
        """`samples` are independent repeats by default; `series=True` when they are
        observations inside one measurement (pings, per-second throughput, frame windows)."""
        values = (samples,) if isinstance(samples, int | float) else tuple(samples)
        if not values:
            raise ValueError(f"metric {key!r} has no samples: report it as missing, not empty")
        check_unit(unit)
        return cls(
            key,
            title,
            unit,
            better,
            tuple(float(v) for v in values),
            summarize(values, series=series),
            note,
        )

    @property
    def value(self) -> float:
        """The headline value: the median of the samples."""
        return self.summary.median


@dataclass(frozen=True)
class Finding:
    """An objective observation that explains a result or flags a problem."""

    id: str
    severity: Severity
    area: str  # domain id; the report shows the domain's title
    message: UserText
    evidence: UserText = ""
    recommendation: UserText = ""
    source: UserText = ""  # why the threshold is what it is (spec, doc, measurement)


@dataclass(frozen=True)
class Outcome:
    """What a benchmark's run function returns."""

    metrics: list[Metric] = field(default_factory=list)
    info: dict[str, Any] = field(default_factory=dict)
    findings: list[Finding] = field(default_factory=list)


@dataclass(frozen=True)
class BenchResult:
    bench_id: str
    domain: str
    status: Status
    reason: UserText
    metrics: tuple[Metric, ...]
    info: Mapping[str, Any]
    findings: tuple[Finding, ...]
    started_at: str
    duration_s: float
    conditions: Mapping[str, Any]  # background load, power source… measured right before the run


class UsageError(ValueError):
    """A problem with what the user asked for (unknown domain, unreadable run): shown as a
    one-line message. Any other exception is a bug and keeps its traceback."""


class BenchSkipped(Exception):
    """Raised by a benchmark when a precondition is missing; the run goes on."""


class BenchUnsupported(Exception):
    """Raised by a benchmark when this platform or hardware cannot run it."""


@dataclass(frozen=True)
class Asset:
    """A downloadable file for one platform. `sha256=None` is never allowed for executables."""

    url: str
    sha256: str
    size_mb: float
    kind: str  # "zip" | "tar.gz" | "tar.xz" | "file"
    entry: str = ""  # path of the main file inside the extracted folder ("" = the folder)


@dataclass(frozen=True)
class ToolSpec:
    """An external program or data file a benchmark needs, pinned by version and checksum."""

    id: str
    version: str
    homepage: str
    license: str
    assets: Mapping[str, Asset]  # key: "<os>-<arch>", e.g. "windows-x86_64", or "any"

    @property
    def title(self) -> Text:  # catalog key `tool.<id>`
        return T(f"tool.{self.id}")


RunFn = Callable[["Context"], Outcome]
SelfDownloadFn = Callable[["BenchPaths", "Level"], float]


@dataclass(frozen=True)
class Benchmark:
    """A registered benchmark. Its title and description (what it measures and why the number
    matters for real use) are catalog entries `bench.<id>.title` / `bench.<id>.what`."""

    id: str
    domain: str
    min_level: Level
    run: RunFn
    platforms: frozenset[str] = PLATFORMS
    tools: tuple[str, ...] = ()
    # Runs without administrator rights by asking Windows for them (UAC) for its probe only
    # (core/elevate.py): the user answers the prompt; No or no answer skips it with the reason.
    asks_admin: bool = False
    opt_in: str = ""  # name of the CLI option that must be set to run it (e.g. "audio_loopback")
    # False: what it measures depends on a device the user chose (an audio interface), not on
    # the PC alone; its comparisons are shown, but it stays out of the module and PC scores.
    scored: bool = True
    # It measures a GPU: it follows `--gpu`, and `--gpu all` repeats it on the other ones.
    per_gpu: bool = False
    est_minutes: Mapping[str, float] = field(default_factory=dict)  # by level, for the plan
    # Extra tools needed only at some levels, e.g. {"deep": ("llama-3.1-8b-q4km",)}.
    level_tools: Mapping[str, tuple[str, ...]] = field(default_factory=dict)
    # Extra tools needed only on some OSes, e.g. {"linux": ("zig",), "darwin": ("zig",)}.
    os_tools: Mapping[str, tuple[str, ...]] = field(default_factory=dict)
    # Downloads the benchmark performs itself (e.g. the Blender launcher fetching Blender):
    # MB still missing for a level, so the runner can include them in the confirmation.
    self_download_mb: SelfDownloadFn | None = None

    @property
    def title(self) -> Text:
        return T(f"bench.{self.id}.title")

    @property
    def what(self) -> Text:
        return T(f"bench.{self.id}.what")

    def tools_for(self, level: Level, os_name: str = "") -> tuple[str, ...]:
        return (
            *self.tools,
            *self.level_tools.get(level.value, ()),
            *self.os_tools.get(os_name, ()),
        )
