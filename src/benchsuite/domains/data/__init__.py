"""Domain `data`: analytics SQL, dataframes, classic machine learning, scientific FFT."""

from benchsuite.core.model import Benchmark, Level, ToolSpec
from benchsuite.core.registry import DomainInfo
from benchsuite.domains.data import dataframe, fft, ml, tpch

DOMAIN = DomainInfo(
    id="data",
    order=70,
)

BENCHMARKS = [
    Benchmark(
        id="data.tpch",
        domain="data",
        min_level=Level.QUICK,
        run=tpch.run,
        est_minutes={"quick": 0.5, "standard": 2.0, "deep": 15.0},
    ),
    Benchmark(
        id="data.dataframe",
        domain="data",
        min_level=Level.QUICK,
        run=dataframe.run,
        est_minutes={"quick": 0.5, "standard": 2.0, "deep": 6.0},
    ),
    Benchmark(
        id="data.fft",
        domain="data",
        min_level=Level.QUICK,
        run=fft.run,
        est_minutes={"quick": 0.3, "standard": 1.0, "deep": 2.0},
    ),
    Benchmark(
        id="data.ml",
        domain="data",
        min_level=Level.STANDARD,
        run=ml.run,
        est_minutes={"quick": 0.5, "standard": 2.0, "deep": 10.0},
    ),
]

TOOLS: list[ToolSpec] = []
