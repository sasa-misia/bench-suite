"""Domain `pcstate`: the current state of the PC — background load, startup, junk and leftovers,
installed programs and their last use, event-log health. Strictly read-only: it measures and
recommends, the user decides and acts."""

from benchsuite.core.model import Benchmark, Level, ToolSpec
from benchsuite.core.registry import DomainInfo, DomainKind
from benchsuite.domains.pcstate import anomalies, disk_usage, events, processes, programs, startup

DOMAIN = DomainInfo(id="pcstate", order=5, kind=DomainKind.STATE)

TOOLS: list[ToolSpec] = []

BENCHMARKS = [
    Benchmark(
        id="pcstate.processes",
        domain="pcstate",
        min_level=Level.QUICK,
        run=processes.run,
        est_minutes={"quick": 0.4, "standard": 0.8, "deep": 1.5},
    ),
    Benchmark(
        id="pcstate.anomalies",
        domain="pcstate",
        min_level=Level.QUICK,
        run=anomalies.run,
        est_minutes={"quick": 0.7, "standard": 0.8, "deep": 1.2},
    ),
    Benchmark(
        id="pcstate.startup",
        domain="pcstate",
        min_level=Level.QUICK,
        run=startup.run,
        est_minutes={"quick": 0.4, "standard": 0.4, "deep": 0.4},
    ),
    Benchmark(
        id="pcstate.disk_usage",
        domain="pcstate",
        min_level=Level.QUICK,
        run=disk_usage.run,
        est_minutes={"quick": 0.8, "standard": 2.5, "deep": 8.0},
    ),
    Benchmark(
        id="pcstate.events",
        domain="pcstate",
        min_level=Level.QUICK,
        run=events.run,
        platforms=frozenset({"windows"}),
        est_minutes={"quick": 0.3, "standard": 0.4, "deep": 0.5},
    ),
    Benchmark(
        id="pcstate.programs",
        domain="pcstate",
        min_level=Level.QUICK,
        run=programs.run,
        platforms=frozenset({"windows"}),
        est_minutes={"quick": 0.5, "standard": 1.5, "deep": 5.0},
    ),
]
