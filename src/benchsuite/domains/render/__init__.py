"""Domain `render`: video encoding with ffmpeg and 3D rendering with the Blender benchmark."""

from benchsuite.core.model import Benchmark, Level, ToolSpec
from benchsuite.core.registry import DomainInfo
from benchsuite.domains.render import blender, tools, video_encode

DOMAIN = DomainInfo(id="render", order=60)

BENCHMARKS = [
    Benchmark(
        id="render.video_encode",
        domain="render",
        min_level=Level.QUICK,
        run=video_encode.run,
        tools=(tools.FFMPEG_ID,),
        per_gpu=True,
        est_minutes={"quick": 1.5, "standard": 4.0, "deep": 9.0},
    ),
    Benchmark(
        id="render.blender",
        domain="render",
        min_level=Level.DEEP,
        run=blender.run,
        tools=(tools.LAUNCHER_ID,),
        self_download_mb=blender.pending_mb,
        per_gpu=True,
        est_minutes={"quick": 4.0, "standard": 4.0, "deep": 15.0},
    ),
]

TOOLS: list[ToolSpec] = [tools.FFMPEG, tools.LAUNCHER]
