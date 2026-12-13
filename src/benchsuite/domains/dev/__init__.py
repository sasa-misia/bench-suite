"""Domain `dev`: what a developer's PC does all day — source trees, git, C compilation."""

from benchsuite.core.model import Benchmark, Level
from benchsuite.core.registry import DomainInfo
from benchsuite.domains.dev import compile_c, filesystem_tree, git
from benchsuite.domains.dev.tools import (
    CPYTHON_SRC,
    LUA_SRC,
    SQLITE_AMALGAMATION,
    TOOLS,
    ZIG,
)

DOMAIN = DomainInfo(
    id="dev",
    order=75,
)

BENCHMARKS = [
    Benchmark(
        id="dev.filesystem_tree",
        domain="dev",
        min_level=Level.QUICK,
        run=filesystem_tree.run,
        tools=(CPYTHON_SRC.id,),
        est_minutes={"quick": 2.0, "standard": 5.0, "deep": 8.0},
    ),
    Benchmark(
        id="dev.git",
        domain="dev",
        min_level=Level.QUICK,
        run=git.run,
        tools=(CPYTHON_SRC.id,),
        est_minutes={"quick": 2.0, "standard": 5.0, "deep": 5.0},
    ),
    Benchmark(
        id="dev.compile_c",
        domain="dev",
        min_level=Level.STANDARD,
        run=compile_c.run,
        tools=(ZIG.id, SQLITE_AMALGAMATION.id, LUA_SRC.id),
        est_minutes={"quick": 2.0, "standard": 5.0, "deep": 8.0},
    ),
]

__all__ = ["BENCHMARKS", "DOMAIN", "TOOLS"]
