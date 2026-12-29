"""What a PC must reach to suit a use (report/uses.py), each value with its source.

The scores say how a PC compares with another one; these say if it is enough, so every limit
comes from outside the suite: a published specification, a study, or real time by definition.
A use is "suitable" when it passes every GOOD check, "borderline" when it passes every FAIR one.
"""

from __future__ import annotations

from dataclasses import dataclass

from benchsuite.core.model import Better
from benchsuite.parameters.audio import LIVE_BUFFER_MAX, LOW_LATENCY_BUFFER_MAX


@dataclass(frozen=True)
class Check:
    """A limit on one metric. `keys`: alternatives, the best one counts (the CPU or the GPU)."""

    bench_id: str
    keys: tuple[str, ...]
    limit: float
    better: Better = Better.HIGHER
    worst_sample: bool = False  # one bad repetition is enough to fail (a dropout is a dropout)
    # A fact of the result that is there only when the metric was tried: with it, a missing
    # metric means "this PC cannot", without it "not measured".
    tried_fact: str = ""
    # The same question measured directly: it replaces this check, an estimate, when it is there.
    direct: Check | None = None


@dataclass(frozen=True)
class Use:
    """Texts in `uses.<id>.*`: title, good, fair, poor, source."""

    id: str
    good: tuple[Check, ...]
    fair: tuple[Check, ...]


# --- audio ---------------------------------------------------------------------------------
# No dropout with a project at 40% load. 128 samples is the buffer Steinberg suggests for
# recording ("Setup Your Audio Interface", steinberg.net); 256 is the largest one playable live
# (parameters/audio.py, Lester & Boley 2007).


def _no_misses(buffer: int) -> Check:
    return Check("audio.dsp_rt", (f"b{buffer}_misses",), 0, Better.LOWER, worst_sample=True)


# --- games ---------------------------------------------------------------------------------
# Recent games are made to run on these two machines: at least as much GPU means the settings
# made for them. Xbox Series S: 4 TFLOPS, 224 GB/s (xbox.com, "Xbox Series S"). Steam Deck LCD:
# 1.6 TFLOPS FP32 (steamdeck.com, "Tech Specs").
SERIES_S_GFLOPS = 4000.0
SERIES_S_NOMINAL_GBS = 224.0
STEAM_DECK_GFLOPS = 1600.0
# Assumption: a measured copy reaches about 80% of the nominal bandwidth (ours reached 178 of
# the 200 GB/s of an Apple M1 Pro, 89%, 2026-12-26; the lower value avoids asking a PC for more
# than the console itself would measure).
COPY_SHARE_OF_NOMINAL = 0.8

# --- video ---------------------------------------------------------------------------------
# By definition: 30 frames/s of 4K footage exported in real time or faster by the GPU, or of
# 1080p footage by the CPU.
REAL_TIME_FPS = 30.0

# --- local AI ------------------------------------------------------------------------------
# Text must appear at least as fast as it is read: 238 words/min (Brysbaert 2019, J. of Memory
# and Language 109, adults, English non-fiction) at 0.75 words per token (OpenAI Help Center).
READING_TOKENS_S = 238 / 60 / 0.75
# The suite measures a 1B model at standard, while useful assistants start around 8B. Derived:
# each token reads the whole model from memory, so speed falls with file size (GGUF Q4_K_M
# files of the two models: 0.81 and 4.92 GB). Assumption: the 8B model fits in memory.
MODEL_1B_GB, MODEL_8B_GB = 0.81, 4.92
TOKENS_S_1B_FOR_8B = READING_TOKENS_S * MODEL_8B_GB / MODEL_1B_GB
_ANSWERING = ("llama1b_gpu_tg128", "llama1b_cpu_tg128")
_MEASURED_8B = Check(
    "ai.llm",
    ("llama8b_gpu_tg128", "llama8b_cpu_tg128"),
    READING_TOKENS_S,
    tried_fact="llama8b_no_memory",  # it did not fit: the estimate would be wrong
)

# --- programming ---------------------------------------------------------------------------
# 10 s is the longest wait that keeps attention on the task (Nielsen, "Response Times: The 3
# Important Limits", nngroup.com). Two everyday waits: building a small C project on every core
# and searching a tree of thousands of files. Assumption: up to a minute is tolerable.
ATTENTION_S = 10.0
TOLERABLE_S = 60.0


def _waits(limit: float) -> tuple[Check, ...]:
    return (
        Check("dev.compile_c", ("lua_njobs",), limit, Better.LOWER),
        Check("dev.filesystem_tree", ("search",), limit, Better.LOWER),
    )


USES = (
    Use("audio", good=(_no_misses(LOW_LATENCY_BUFFER_MAX),), fair=(_no_misses(LIVE_BUFFER_MAX),)),
    Use(
        "games",
        good=(
            Check("gpu.compute", ("fp32_fma_gflops",), SERIES_S_GFLOPS),
            Check(
                "gpu.compute", ("copy_bandwidth_gbs",), SERIES_S_NOMINAL_GBS * COPY_SHARE_OF_NOMINAL
            ),
        ),
        fair=(Check("gpu.compute", ("fp32_fma_gflops",), STEAM_DECK_GFLOPS),),
    ),
    Use(
        "video",
        good=(
            Check(
                "render.video_encode",
                ("hw_hevc_2160p", "hw_h264_2160p"),
                REAL_TIME_FPS,
                tried_fact="hw_encoders",
            ),
        ),
        fair=(Check("render.video_encode", ("x264_1080p",), REAL_TIME_FPS),),
    ),
    Use(
        "ai",
        good=(Check("ai.llm", _ANSWERING, TOKENS_S_1B_FOR_8B, direct=_MEASURED_8B),),
        fair=(Check("ai.llm", _ANSWERING, READING_TOKENS_S),),
    ),
    Use("programming", good=_waits(ATTENTION_S), fair=_waits(TOLERABLE_S)),
)
