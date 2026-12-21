"""Domain `integrity`: are the system files, drivers and shared libraries all there and
unaltered? Read-only: it verifies and explains the repair, the user runs it."""

from benchsuite.core.model import Benchmark, Level, ToolSpec
from benchsuite.core.registry import DomainInfo, DomainKind
from benchsuite.domains.integrity import components, libraries, system_scan

DOMAIN = DomainInfo(id="integrity", order=7, kind=DomainKind.STATE)

TOOLS: list[ToolSpec] = []

BENCHMARKS = [
    Benchmark(
        id="integrity.components",
        domain="integrity",
        min_level=Level.QUICK,
        run=components.run,
        platforms=frozenset({"windows"}),
        est_minutes={"quick": 0.4, "standard": 0.4, "deep": 0.4},
    ),
    Benchmark(
        id="integrity.libraries",
        domain="integrity",
        min_level=Level.QUICK,
        run=libraries.run,
        platforms=frozenset({"windows"}),
        est_minutes={"quick": 0.4, "standard": 1.5, "deep": 5.0},
    ),
    Benchmark(
        id="integrity.system_scan",
        domain="integrity",
        min_level=Level.STANDARD,
        run=system_scan.run,
        asks_admin=True,  # Windows: DISM and sfc, started with the administrator prompt
        est_minutes={"standard": 8.0, "deep": 25.0},
    ),
]
