"""Domain `memory`: RAM bandwidth (STREAM) and cache/DRAM latency."""

from benchsuite.core.model import Benchmark, Level, ToolSpec
from benchsuite.core.registry import DomainInfo
from benchsuite.domains.dev.tools import ZIG_ID
from benchsuite.domains.memory import bandwidth, latency
from benchsuite.parameters.memory import DOMAIN_ORDER, EST_MINUTES_BANDWIDTH, EST_MINUTES_LATENCY

DOMAIN = DomainInfo(
    id="memory",
    order=DOMAIN_ORDER,
)

BENCHMARKS = [
    Benchmark(
        id="memory.bandwidth",
        domain="memory",
        min_level=Level.QUICK,
        run=bandwidth.run,
        est_minutes=EST_MINUTES_BANDWIDTH,
    ),
    Benchmark(
        id="memory.latency",
        domain="memory",
        min_level=Level.QUICK,
        run=latency.run,
        os_tools={"linux": (ZIG_ID,), "darwin": (ZIG_ID,)},  # builds the portable C probe
        est_minutes=EST_MINUTES_LATENCY,
    ),
]

TOOLS: list[ToolSpec] = []
