"""render.video_encode: ffmpeg encoding throughput, CPU encoders at 1080p and hardware at 4K."""

from __future__ import annotations

import itertools
from dataclasses import dataclass
from pathlib import Path

from benchsuite.core import proc
from benchsuite.core.context import Context
from benchsuite.core.gpus import GpuChoice
from benchsuite.core.i18n import T, Text, UserText
from benchsuite.core.model import (
    BenchSkipped,
    BenchUnsupported,
    Better,
    Finding,
    Level,
    Metric,
    Outcome,
    Severity,
)
from benchsuite.domains.render.ffmpeg_parse import encode_rate, parse_progress
from benchsuite.domains.render.tools import FFMPEG_ID
from benchsuite.parameters.render import (
    CPU_ENCODERS,
    CPU_FRAMES,
    CPU_HEIGHT,
    CPU_WIDTH,
    ENCODER_BY_PCI_VENDOR,
    FFMPEG_TIMEOUT_S,
    FRAMES_GROWTH,
    FRAMES_GROWTH_STEPS,
    GPU_CODECS,
    GPU_FRAMES,
    GPU_HEIGHT,
    GPU_VENDORS,
    GPU_WIDTH,
    PROBE_FRAMES,
    PROBE_TIMEOUT_S,
    RUNS,
    SOURCE_LOOP_FRAMES,
    SOURCE_NOISE_STRENGTH,
    SOURCE_RATE_FPS,
    STATS_PERIOD_S,
    STEADY_MIN_WINDOW_S,
    STEADY_SKIP_PCT,
    SVTAV1_MIN_LEVEL,
)

AREA = "render"


class PassTooShort(Exception):
    """ffmpeg finished before a steady rate could be read: the pass needs more frames."""


CODEC_LABEL = {"h264": "H.264", "hevc": "HEVC", "av1": "AV1"}


@dataclass(frozen=True)
class Source:
    width: int
    height: int
    pix_fmt: str

    def lavfi(self) -> str:
        """Grainy synthetic clip replayed from RAM (see parameters/render.py)."""
        return (
            f"testsrc2=size={self.width}x{self.height}:rate={SOURCE_RATE_FPS},"
            f"noise=alls={SOURCE_NOISE_STRENGTH}:allf=t+u,format={self.pix_fmt},"
            f"loop=loop=-1:size={SOURCE_LOOP_FRAMES}"
        )


CPU_SOURCE = Source(CPU_WIDTH, CPU_HEIGHT, "yuv420p")
GPU_SOURCE = Source(GPU_WIDTH, GPU_HEIGHT, "nv12")  # native input of NVENC/AMF/QSV/VideoToolbox


def ffmpeg_args(
    ffmpeg: Path, source: Source, encoder: str, extra: tuple[str, ...], frames: int
) -> list[str]:
    return [
        str(ffmpeg), "-hide_banner", "-nostdin", "-nostats", "-loglevel", "error",
        "-progress", "pipe:1", "-stats_period", str(STATS_PERIOD_S),
        "-f", "lavfi", "-i", source.lavfi(),
        "-frames:v", str(frames), "-c:v", encoder, *extra, "-f", "null", "-",
    ]  # fmt: skip


def _one_pass(
    ctx: Context,
    ffmpeg: Path,
    source: Source,
    encoder: str,
    extra: tuple[str, ...],
    frames: int,
    log_name: str,
) -> float:
    result = proc.run(
        ffmpeg_args(ffmpeg, source, encoder, extra, frames),
        timeout_s=FFMPEG_TIMEOUT_S,
        log_to=ctx.raw_dir / log_name,
    )
    rate = encode_rate(parse_progress(result.stdout), STEADY_SKIP_PCT, STEADY_MIN_WINDOW_S)
    if rate is None or rate.frames < frames:
        raise proc.ProcessError(f"{encoder}: ffmpeg did not report a complete pass ({log_name})")
    if not rate.steady:
        raise PassTooShort(log_name)
    return rate.fps


def _measure(
    ctx: Context,
    ffmpeg: Path,
    source: Source,
    encoder: str,
    extra: tuple[str, ...],
    frames: int,
) -> tuple[list[float], int]:
    """The samples and the frames per pass they needed (more than asked on a fast PC)."""
    counter = itertools.count(1)

    def passes(n: int) -> list[float]:
        return ctx.repeat(
            lambda: _one_pass(
                ctx, ffmpeg, source, encoder, extra, n, f"{encoder}_{next(counter)}.log"
            ),
            runs=ctx.param(RUNS),
            warmup=0,
        )

    tried = [frames * FRAMES_GROWTH**step for step in range(FRAMES_GROWTH_STEPS + 1)]
    for n in tried:
        try:
            return passes(n), n
        except PassTooShort as exc:
            ctx.log.info("%s: pass too short for a steady rate (%s), %d frames", encoder, exc, n)
            if n != tried[-1]:
                ctx.progress(_encoding(encoder, source, n * FRAMES_GROWTH))
    raise proc.ProcessError(f"{encoder}: no steady rate even with {tried[-1]} frames per pass")


def _opens(ctx: Context, ffmpeg: Path, encoder: str) -> bool:
    result = proc.run(
        ffmpeg_args(ffmpeg, GPU_SOURCE, encoder, (), PROBE_FRAMES),
        timeout_s=PROBE_TIMEOUT_S,
        log_to=ctx.raw_dir / f"probe_{encoder}.log",
        check=False,
    )
    return result.returncode == 0


def run(ctx: Context) -> Outcome:
    ffmpeg = ctx.tools.path(FFMPEG_ID)
    metrics: list[Metric] = []
    cpu_frames = ctx.param(CPU_FRAMES)
    gpu_frames = ctx.param(GPU_FRAMES)
    info: dict[str, object] = {
        "source": T(
            "render.video_encode.info.source",
            noise=SOURCE_NOISE_STRENGTH,
            fps=SOURCE_RATE_FPS,
            loop=SOURCE_LOOP_FRAMES,
        ),
        "rate": T("render.video_encode.info.rate", skip=STEADY_SKIP_PCT),
        "bitrate": T("render.video_encode.info.bitrate"),
        "workload": workload(ctx.level, cpu_frames, gpu_frames),
    }
    frames_used: dict[str, int] = {}
    for key, encoder, extra in () if ctx.gpu_only else CPU_ENCODERS:
        if encoder == "libsvtav1" and not ctx.level.includes(Level(SVTAV1_MIN_LEVEL)):
            continue
        ctx.progress(_encoding(encoder, CPU_SOURCE, cpu_frames))
        samples, used = _measure(ctx, ffmpeg, CPU_SOURCE, encoder, extra, cpu_frames)
        frames_used[encoder] = used
        metrics.append(
            Metric.of(
                key,
                T(
                    "render.video_encode.metric.cpu",
                    encoder=encoder,
                    preset=" ".join(extra),
                    height=CPU_HEIGHT,
                ),
                "fps",
                Better.HIGHER,
                samples,
            )
        )
    vendors = encoder_vendors(ctx.gpu)
    if not vendors and ctx.gpu is not None:
        reason = T("render.video_encode.skip.same_vendor", gpu=ctx.gpu.main.name)
        if ctx.gpu_only:
            raise BenchUnsupported(reason)
        info["not_run"] = [reason]
    hw, tried = _hardware(ctx, ffmpeg, gpu_frames, frames_used, vendors) if vendors else ([], {})
    if hw and ctx.gpu is not None:
        if encoder_is_certain(ctx.gpu):
            info["gpu_tested"] = ctx.gpu.main.name
        else:
            info["encoder_gpu"] = T("render.video_encode.info.gpu_uncertain")
    metrics += hw
    info["frames_used"] = frames_used
    info["hw_encoders"] = tried
    if not metrics:
        raise BenchSkipped(T("render.video_encode.skip.no_encoder"))
    return Outcome(metrics=metrics, info=info, findings=_findings(hw, tried, vendors, ctx.gpu))


def workload(level: Level, cpu_frames: int, gpu_frames: int) -> dict[str, object]:
    """Every parameter that defines what the metric keys measure (compared by `bench compare`).
    The frames are those asked: a fast PC may need more for a steady rate (`frames_used`), and
    the rate is the same quantity, so runs stay comparable (assumption: the steady rate does
    not depend on the length of the pass once start-up is excluded).
    The hardware encoder chosen (NVENC, AMF, QSV, VideoToolbox) is the machine, not the
    workload: it is in the metric title, so machines with different GPUs stay comparable."""
    cpu = [
        f"{encoder} {' '.join(extra)}"
        for _, encoder, extra in CPU_ENCODERS
        if encoder != "libsvtav1" or level.includes(Level(SVTAV1_MIN_LEVEL))
    ]
    return {
        "cpu_resolution": f"{CPU_WIDTH}x{CPU_HEIGHT}",
        "cpu_frames": cpu_frames,
        "cpu_presets": "; ".join(cpu),
        "gpu_resolution": f"{GPU_WIDTH}x{GPU_HEIGHT}",
        "gpu_frames": gpu_frames,
        "gpu_presets": "default",
        "source": "testsrc2+noise",
        "source_noise": SOURCE_NOISE_STRENGTH,
        "source_fps": SOURCE_RATE_FPS,
        "source_loop_frames": SOURCE_LOOP_FRAMES,
        "steady_skip_pct": STEADY_SKIP_PCT,
        "steady_min_window_s": STEADY_MIN_WINDOW_S,
    }


def _encoding(encoder: str, source: Source, frames: int) -> Text:
    return T(
        "render.video_encode.progress.encoding",
        encoder=encoder,
        width=source.width,
        height=source.height,
        frames=frames,
    )


def encoder_vendors(choice: GpuChoice | None) -> tuple[str, ...]:
    """The encoder families of the chosen GPU; all of them when its vendor is not known.

    An encoder is opened by vendor, not by GPU: with two GPUs of one vendor ffmpeg uses the
    first, assumed to be the main one: for the second there is none (its numbers would carry
    the wrong name)."""
    if choice is None:
        return GPU_VENDORS
    vendor = choice.main.vendor_id
    same = [g for g in choice.present if g.vendor_id == vendor]
    if choice.main != (same[0] if same else choice.main):
        return ()
    encoder = ENCODER_BY_PCI_VENDOR.get(vendor)
    return GPU_VENDORS if encoder is None else (encoder,)


def encoder_is_certain(choice: GpuChoice) -> bool:
    """False when ffmpeg may have opened the encoder of another GPU: a second one of the same
    maker, or several GPUs whose makers are not known."""
    vendor = choice.main.vendor_id
    if vendor not in ENCODER_BY_PCI_VENDOR:
        return len(choice.present) == 1
    return sum(1 for g in choice.present if g.vendor_id == vendor) == 1


def hw_candidates(codec: str, vendors: tuple[str, ...] = GPU_VENDORS) -> list[str]:
    """ffmpeg encoder names tried for a codec: `<codec>_<vendor>`, e.g. `hevc_videotoolbox`.
    An encoder missing from the build or the hardware (e.g. AV1 on VideoToolbox) fails to open
    in the probe and is reported as unavailable."""
    return [f"{codec}_{vendor}" for vendor in vendors]


def _hardware(
    ctx: Context, ffmpeg: Path, frames: int, frames_used: dict[str, int], vendors: tuple[str, ...]
) -> tuple[list[Metric], dict[str, UserText]]:
    metrics: list[Metric] = []
    tried: dict[str, UserText] = {}
    for codec in GPU_CODECS:
        candidates = hw_candidates(codec, vendors)
        chosen = next((e for e in candidates if _opens(ctx, ffmpeg, e)), None)
        tried[codec] = chosen or T("render.video_encode.info.hw_none", candidates=candidates)
        if chosen is None:
            continue
        ctx.progress(_encoding(chosen, GPU_SOURCE, frames))
        samples, frames_used[chosen] = _measure(ctx, ffmpeg, GPU_SOURCE, chosen, (), frames)
        metrics.append(
            Metric.of(
                f"hw_{codec}_{GPU_HEIGHT}p",
                T(
                    "render.video_encode.metric.hw",
                    codec=CODEC_LABEL[codec],
                    height=GPU_HEIGHT,
                    encoder=chosen,
                ),
                "fps",
                Better.HIGHER,
                samples,
            )
        )
    return metrics, tried


def _findings(
    hw: list[Metric],
    tried: dict[str, UserText],
    vendors: tuple[str, ...],
    choice: GpuChoice | None,
) -> list[Finding]:
    if not vendors:
        return []  # not tried: nothing is known about its encoders
    if not hw:
        return [
            Finding(
                "render.no_hw_encoder",
                Severity.INFO,
                AREA,
                T("render.video_encode.finding.no_hw_encoder.message")
                if choice is None
                else T("render.video_encode.finding.no_hw_encoder.on_gpu", gpu=choice.main.name),
                evidence=T(
                    "render.video_encode.finding.no_hw_encoder.evidence",
                    candidates=[c for codec in GPU_CODECS for c in hw_candidates(codec, vendors)],
                ),
                recommendation=T("render.video_encode.finding.no_hw_encoder.recommendation"),
                source=T("render.video_encode.finding.no_hw_encoder.source"),
            )
        ]
    out: list[Finding] = []
    for metric in hw:
        if metric.value < SOURCE_RATE_FPS:
            out.append(
                Finding(
                    f"render.hw_below_realtime_{metric.key}",
                    Severity.INFO,
                    AREA,
                    T(
                        "render.video_encode.finding.hw_below_realtime.message",
                        metric=metric.title,
                        fps=metric.value,
                        height=GPU_HEIGHT,
                        rate=SOURCE_RATE_FPS,
                    ),
                    evidence=T(
                        "render.video_encode.finding.hw_below_realtime.evidence", fps=metric.value
                    ),
                    recommendation=T(
                        "render.video_encode.finding.hw_below_realtime.recommendation"
                    ),
                    source=T(
                        "render.video_encode.finding.hw_below_realtime.source",
                        rate=SOURCE_RATE_FPS,
                    ),
                )
            )
    return out
