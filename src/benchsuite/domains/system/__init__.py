"""Domain `system`: hardware report and health of the machine. Runs first in every run."""

from benchsuite.core.model import Benchmark, Level, ToolSpec
from benchsuite.core.registry import DomainInfo, DomainKind
from benchsuite.domains.system import inventory, settings

DOMAIN = DomainInfo(id="system", order=0, kind=DomainKind.STATE)

BENCHMARKS = [
    Benchmark(id="system.inventory", domain="system", min_level=Level.QUICK, run=inventory.run),
    Benchmark(
        id="system.settings",
        domain="system",
        min_level=Level.QUICK,
        run=settings.run,
        platforms=frozenset({"windows"}),
        est_minutes={"quick": 0.2, "standard": 0.2, "deep": 0.2},
    ),
]

TOOLS: list[ToolSpec] = []
