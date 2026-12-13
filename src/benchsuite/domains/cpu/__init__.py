"""Domain `cpu`: compression, the 7-Zip rating, dense linear algebra and sustained load."""

from benchsuite.core.model import Benchmark, Level, ToolSpec
from benchsuite.core.registry import DomainInfo
from benchsuite.domains.cpu import blas, compress, sevenzip, sustained
from benchsuite.parameters.cpu import (
    DOMAIN_ORDER,
    EST_MINUTES_BLAS,
    EST_MINUTES_COMPRESS,
    EST_MINUTES_SEVENZIP,
    EST_MINUTES_SUSTAINED,
)

DOMAIN = DomainInfo(
    id="cpu",
    order=DOMAIN_ORDER,
)

BENCHMARKS = [
    Benchmark(
        id="cpu.compress",
        domain="cpu",
        min_level=Level.QUICK,
        run=compress.run,
        est_minutes=EST_MINUTES_COMPRESS,
    ),
    Benchmark(
        id="cpu.7zip",
        domain="cpu",
        min_level=Level.QUICK,
        run=sevenzip.run,
        tools=(sevenzip.TOOL_ID,),
        est_minutes=EST_MINUTES_SEVENZIP,
    ),
    Benchmark(
        id="cpu.blas",
        domain="cpu",
        min_level=Level.QUICK,
        run=blas.run,
        est_minutes=EST_MINUTES_BLAS,
    ),
    Benchmark(
        id="cpu.sustained",
        domain="cpu",
        min_level=Level.STANDARD,
        run=sustained.run,
        est_minutes=EST_MINUTES_SUSTAINED,
    ),
]

TOOLS: list[ToolSpec] = [sevenzip.TOOL]
