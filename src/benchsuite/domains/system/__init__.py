"""Domain `system`: hardware report and health of the machine. Runs first in every run."""

from benchsuite.core.model import Benchmark, Level, ToolSpec
from benchsuite.core.registry import DomainInfo
from benchsuite.domains.system import inventory

DOMAIN = DomainInfo(id="system", order=0)

BENCHMARKS = [
    Benchmark(id="system.inventory", domain="system", min_level=Level.QUICK, run=inventory.run),
]

TOOLS: list[ToolSpec] = []
