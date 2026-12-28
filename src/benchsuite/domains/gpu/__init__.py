"""Domain `gpu`: GPU compute, game-like rendering and frame times of real games."""

from benchsuite.core.model import Asset, Benchmark, Level, ToolSpec
from benchsuite.core.registry import DomainInfo
from benchsuite.domains.gpu import compute, frametimes, raster, sustained

DOMAIN = DomainInfo(id="gpu", order=50)

BENCHMARKS = [
    Benchmark(
        id="gpu.compute",
        domain="gpu",
        min_level=Level.QUICK,
        run=compute.run,
        per_gpu=True,
        est_minutes={"quick": 0.3, "standard": 0.5, "deep": 1.0},
    ),
    Benchmark(
        id="gpu.raster",
        domain="gpu",
        min_level=Level.QUICK,
        run=raster.run,
        per_gpu=True,
        est_minutes={"quick": 0.3, "standard": 2.5, "deep": 5.0},
    ),
    Benchmark(
        id="gpu.sustained",
        domain="gpu",
        min_level=Level.DEEP,
        run=sustained.run,
        per_gpu=True,
        est_minutes={"quick": 3.0, "standard": 4.0, "deep": 6.0},
    ),
    Benchmark(
        id="gpu.frametimes",
        domain="gpu",
        min_level=Level.QUICK,
        run=frametimes.run,
        platforms=frozenset({"windows"}),
        tools=("presentmon",),
        opt_in="game_process",
        scored=False,  # it depends on the game, its settings and the scene, not on the PC alone
        asks_admin=True,  # PresentMon, when this user may not trace ETW
        est_minutes={"quick": 1.0, "standard": 1.5, "deep": 2.5},
    ),
]

TOOLS: list[ToolSpec] = [
    ToolSpec(
        id="presentmon",
        version="2.6.1",
        homepage="https://github.com/GameTechDev/PresentMon",
        license="MIT",
        assets={
            "windows-x86_64": Asset(
                url="https://github.com/GameTechDev/PresentMon/releases/download/v2.6.1/"
                "PresentMon-2.6.1-x64.exe",
                # GitHub release API asset "digest" of PresentMon-2.6.1-x64.exe (980 320 bytes)
                sha256="809c339627136cb618b1c702a330045614d90bed42a9a4c74f0d817d8142845a",
                size_mb=0.98,
                kind="file",
                entry="PresentMon.exe",
            ),
        },
    ),
]
