"""Domain `ai`: local inference of language models with llama.cpp."""

from benchsuite.core.model import Benchmark, Level, ToolSpec
from benchsuite.core.registry import DomainInfo
from benchsuite.domains.ai import llm, tools
from benchsuite.parameters.ai import MODELS as LEVEL_MODELS

DOMAIN = DomainInfo(id="ai", order=80)

BENCHMARKS = [
    Benchmark(
        id="ai.llm",
        domain="ai",
        min_level=Level.STANDARD,
        run=llm.run,
        tools=(tools.CPU_ID, tools.GPU_ID),
        level_tools=LEVEL_MODELS,
        per_gpu=True,
        est_minutes={"quick": 1.5, "standard": 2.5, "deep": 12.0},
    ),
]

TOOLS: list[ToolSpec] = [tools.LLAMA_CPU, tools.LLAMA_GPU, tools.MODEL_1B, tools.MODEL_8B]
