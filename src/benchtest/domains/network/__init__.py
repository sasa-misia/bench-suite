"""Domain `network`: latency, jitter and loss (gateway, Internet, DNS), throughput and
latency under load (bufferbloat)."""

from benchtest.core.model import Benchmark, Level, ToolSpec
from benchtest.core.registry import DomainInfo
from benchtest.domains.network import latency, throughput
from benchtest.parameters.network import DOMAIN_ORDER, EST_MINUTES_LATENCY, EST_MINUTES_THROUGHPUT

DOMAIN = DomainInfo(id="network", order=DOMAIN_ORDER)

TOOLS: list[ToolSpec] = []

BENCHMARKS = [
    Benchmark(
        id="network.latency",
        domain="network",
        min_level=Level.QUICK,
        run=latency.run,
        est_minutes=EST_MINUTES_LATENCY,
    ),
    Benchmark(
        id="network.throughput",
        domain="network",
        min_level=Level.QUICK,
        run=throughput.run,
        est_minutes=EST_MINUTES_THROUGHPUT,
    ),
]
