"""Domain `system`: hardware report and health of the machine. Runs first in every run."""

from benchtest.core.model import Benchmark, Level, ToolSpec
from benchtest.core.registry import DomainInfo
from benchtest.domains.system import inventory

DOMAIN = DomainInfo(id="system", order=0)

BENCHMARKS = [
    Benchmark(id="system.inventory", domain="system", min_level=Level.QUICK, run=inventory.run),
]

TOOLS: list[ToolSpec] = []
