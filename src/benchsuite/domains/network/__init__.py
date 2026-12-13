"""Domain `network`: latency, jitter and loss (gateway, Internet, DNS), throughput and
latency under load (bufferbloat)."""

from benchsuite.core.model import Benchmark, Level, ToolSpec
from benchsuite.core.registry import DomainInfo, DomainKind
from benchsuite.domains.network import latency, throughput
from benchsuite.parameters.network import DOMAIN_ORDER, EST_MINUTES_LATENCY, EST_MINUTES_THROUGHPUT

DOMAIN = DomainInfo(id="network", order=DOMAIN_ORDER, kind=DomainKind.CONNECTION)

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
