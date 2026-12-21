"""Domain `audio`: real-time audio production (DAW buffers, DSP headroom, drivers, devices)."""

from benchsuite.core.model import Benchmark, Level, ToolSpec
from benchsuite.core.registry import DomainInfo
from benchsuite.domains.audio import device_stream, driver_latency, dsp_rt, loopback
from benchsuite.domains.dev.tools import ZIG_ID

DOMAIN = DomainInfo(id="audio", order=40)

BENCHMARKS = [
    Benchmark(
        id="audio.dsp_rt",
        domain="audio",
        min_level=Level.QUICK,
        run=dsp_rt.run,
        tools=(ZIG_ID,),  # builds the portable C engine, the same on every system
        # standard and deep from dsp_rt.expected_seconds (5 and 26 min)
        est_minutes={"quick": 1.0, "standard": 5.0, "deep": 26.0},
    ),
    Benchmark(
        id="audio.driver_latency",
        domain="audio",
        min_level=Level.QUICK,
        run=driver_latency.run,
        platforms=frozenset({"windows"}),
        tools=(ZIG_ID,),  # builds the ETW probe
        asks_admin=True,  # a kernel trace session: the probe alone runs as administrator
        # A diagnosis of drivers, not a speed: compared, but in no score (and it runs only as
        # administrator, so a score would change with how the terminal was opened).
        scored=False,
        # DRIVER_TRACE_SECONDS plus start and stop
        est_minutes={"quick": 0.3, "standard": 0.7, "deep": 2.2},
    ),
    Benchmark(
        id="audio.device_stream",
        domain="audio",
        min_level=Level.QUICK,
        run=device_stream.run,
        opt_in="audio_device",  # the device the user names: the PC test is audio.dsp_rt
        scored=False,
        est_minutes={"quick": 0.5, "standard": 2.0, "deep": 6.0},
    ),
    Benchmark(
        id="audio.loopback",
        domain="audio",
        min_level=Level.QUICK,
        run=loopback.run,
        opt_in="audio_loopback",
        scored=False,
        est_minutes={"quick": 0.5, "standard": 1.0, "deep": 3.0},
    ),
]

TOOLS: list[ToolSpec] = []
