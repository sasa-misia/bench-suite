"""audio.device_stream: the real output device at DAW buffer sizes, with a DSP load, in silence.

For each buffer size an output stream is opened on the chosen device (WASAPI exclusive on
Windows when accepted), a callback runs a FIR filter load calibrated to a fixed share of the
buffer period and writes zeros (never an audible signal). PortAudio's output-underflow flags
count the xruns; the time between callbacks vs the nominal period gives the cadence jitter.
"""

from __future__ import annotations

import statistics
import time
from dataclasses import dataclass
from types import ModuleType
from typing import Any

import numpy as np
import numpy.typing as npt

from benchsuite.core.context import Context
from benchsuite.core.i18n import T, UserText
from benchsuite.core.model import Better, Finding, Metric, Outcome, Severity
from benchsuite.domains.audio import devices
from benchsuite.parameters.audio import (
    LIVE_BUFFER_MAX,
    MS_PER_S,
    STREAM_BUFFERS,
    STREAM_BURST_FRACTION,
    STREAM_CALIBRATION_REPS,
    STREAM_CAPACITY_FACTOR,
    STREAM_FIR_TAPS,
    STREAM_LATENCY_BUFFERS,
    STREAM_LOAD_PCT,
    STREAM_RUNS,
    STREAM_SECONDS,
    STREAM_SETTLE_S,
    US_PER_S,
)

PCT_P99 = 99.0


@dataclass(frozen=True)
class StreamRun:
    callbacks: int
    underflows: int
    jitter_p99_us: float
    jitter_max_us: float
    interval_p50_us: float
    interval_p99_us: float
    proc_p99_pct: float
    frames_median: int
    latency_s: float


def interval_jitter_us(
    entry_s: npt.NDArray[np.float64], frames: npt.NDArray[np.int64], rate: int
) -> npt.NDArray[np.float64]:
    """|time between callbacks - nominal period of the previous callback|, in µs."""
    intervals = np.diff(entry_s)
    nominal = frames[:-1] / rate
    return np.asarray(np.abs(intervals - nominal) * US_PER_S)


class _Callback:
    """The audio callback: DSP load, silence, timing and status recorded in place."""

    def __init__(self, capacity: int, blocksize: int, reps: int):
        rng = np.random.default_rng(0)
        self.work = rng.standard_normal(blocksize)
        self.fir = np.hanning(STREAM_FIR_TAPS) / STREAM_FIR_TAPS
        self.reps = reps
        self.entry = np.zeros(capacity)
        self.proc = np.zeros(capacity)
        self.frames = np.zeros(capacity, dtype=np.int64)
        self.underflow = np.zeros(capacity, dtype=bool)
        self.n = 0
        self.sink = 0.0

    def dsp(self, frames: int) -> float:
        return float(np.convolve(self.work[:frames], self.fir, "same")[0])

    def __call__(self, outdata: Any, frames: int, _time: Any, status: Any) -> None:
        t0 = time.perf_counter()
        outdata.fill(0)
        for _ in range(self.reps):
            self.sink += self.dsp(frames)
        i = self.n
        if i < len(self.entry):
            self.entry[i] = t0
            self.frames[i] = frames
            self.underflow[i] = bool(status.output_underflow)
            self.proc[i] = time.perf_counter() - t0
            self.n = i + 1


def _calibrate(blocksize: int, period_s: float) -> int:
    probe = _Callback(1, blocksize, 1)
    times = []
    for _ in range(STREAM_CALIBRATION_REPS):
        t0 = time.perf_counter()
        probe.dsp(blocksize)
        times.append(time.perf_counter() - t0)
    unit = statistics.median(times)
    return max(1, round(STREAM_LOAD_PCT / 100 * period_s / unit))


def _one_run(
    sd: ModuleType, ep: devices.Endpoint, mode: devices.Mode, blocksize: int, seconds: float
) -> StreamRun:
    period = blocksize / mode.rate
    capacity = round(seconds / period * STREAM_CAPACITY_FACTOR) + 1
    cb = _Callback(capacity, blocksize, _calibrate(blocksize, period))
    with sd.OutputStream(
        device=ep.index,
        samplerate=mode.rate,
        blocksize=blocksize,
        dtype="float32",
        channels=min(2, ep.channels),
        latency=STREAM_LATENCY_BUFFERS * period,
        extra_settings=mode.extra,
        callback=cb,
    ) as stream:
        time.sleep(seconds)
        latency = float(stream.latency)
    n = cb.n
    entry, frames = cb.entry[:n], cb.frames[:n]
    keep = entry >= entry[0] + STREAM_SETTLE_S
    if np.count_nonzero(keep) < 2:
        raise RuntimeError(f"only {n} callbacks in {seconds:.0f} s at {blocksize} samples")
    jitter = interval_jitter_us(entry[keep], frames[keep], mode.rate)
    proc_pct = cb.proc[:n][keep] / (frames[keep] / mode.rate) * 100
    intervals = np.diff(entry[keep]) * US_PER_S
    return StreamRun(
        callbacks=int(np.count_nonzero(keep)),
        underflows=int(np.count_nonzero(cb.underflow[:n][keep])),
        jitter_p99_us=float(np.percentile(jitter, PCT_P99)),
        jitter_max_us=float(np.max(jitter)),
        interval_p50_us=float(np.median(intervals)),
        interval_p99_us=float(np.percentile(intervals, PCT_P99)),
        proc_p99_pct=float(np.percentile(proc_pct, PCT_P99)),
        frames_median=int(np.median(frames[keep])),
        latency_s=latency,
    )


def run(ctx: Context) -> Outcome:
    sd = devices.load_sounddevice()
    ep = devices.find(sd, ctx.options.audio_device, "output")
    mode, rejected = devices.pick_mode(sd, [(ep, "output")], channels=2)
    info: dict[str, Any] = {
        "device": ep.name,
        "host_api": ep.host_api,
        "mode": mode.label,
        "rate": mode.rate,
        "exclusive": mode.exclusive,
        "rejected_modes": rejected,
        "load_pct": STREAM_LOAD_PCT,
        "per_buffer": {},
        "errors": {},
    }
    seconds, runs = ctx.param(STREAM_SECONDS), ctx.param(STREAM_RUNS)
    info["workload"] = {
        "buffers": ",".join(str(b) for b in ctx.param(STREAM_BUFFERS)),
        "seconds": seconds,
        "runs": runs,
        "load_pct": STREAM_LOAD_PCT,
        "fir_taps": STREAM_FIR_TAPS,
        "settle_s": STREAM_SETTLE_S,
        "latency_buffers": STREAM_LATENCY_BUFFERS,
    }
    metrics: list[Metric] = []
    xrun_buffers: dict[int, int] = {}
    bursty: dict[int, float] = {}
    for buf in ctx.param(STREAM_BUFFERS):
        ctx.progress(
            T(
                "audio.device_stream.progress.buffer",
                device=ep.name,
                mode=mode.label,
                buffer=buf,
                runs=runs,
                seconds=seconds,
            )
        )
        try:
            results = [_one_run(sd, ep, mode, buf, seconds) for _ in range(runs)]
        except sd.PortAudioError as exc:
            info["errors"][buf] = str(exc)
            continue
        info["per_buffer"][buf] = [r.__dict__ for r in results]
        parts: list[UserText] = [
            T(
                "audio.device_stream.note.base",
                host_api=ep.host_api,
                mode=mode.label,
                load=STREAM_LOAD_PCT,
            )
        ]
        if results[0].frames_median != buf:
            parts.append(
                T("audio.device_stream.note.driver_frames", frames=results[0].frames_median)
            )
        nominal_us = results[0].frames_median / mode.rate * US_PER_S
        if results[0].interval_p50_us < STREAM_BURST_FRACTION * nominal_us:
            bursty[buf] = results[0].interval_p99_us / US_PER_S * MS_PER_S
            parts.append(T("audio.device_stream.note.bursty", ms=bursty[buf]))
        note = T("audio.device_stream.note.parts", parts=parts)
        metrics.append(
            Metric.of(
                f"b{buf}_underflows",
                T("audio.device_stream.metric.underflows", buffer=buf),
                "count",
                Better.LOWER,
                [r.underflows for r in results],
                note,
            )
        )
        metrics.append(
            Metric.of(
                f"b{buf}_jitter_p99_us",
                T("audio.device_stream.metric.jitter_p99", buffer=buf),
                "us",
                Better.LOWER,
                [r.jitter_p99_us for r in results],
                note,
            )
        )
        xruns = sum(r.underflows for r in results)
        if xruns and buf <= LIVE_BUFFER_MAX:
            xrun_buffers[buf] = xruns
    findings = _findings(xrun_buffers, info) + _burst_findings(bursty, info)
    return Outcome(metrics=metrics, info=info, findings=findings)


def _findings(xrun_buffers: dict[int, int], info: dict[str, Any]) -> list[Finding]:
    if not xrun_buffers:
        return []
    return [
        Finding(
            "audio.device_xruns",
            Severity.WARNING,
            "audio",
            T(
                "audio.device_stream.finding.xruns.message",
                device=info["device"],
                mode=info["mode"],
            ),
            evidence=T(
                "audio.device_stream.finding.xruns.evidence",
                items=[
                    T("audio.device_stream.evidence.xruns", buffer=b, count=n)
                    for b, n in sorted(xrun_buffers.items())
                ],
                load=info["load_pct"],
            ),
            recommendation=T("audio.device_stream.finding.xruns.recommendation"),
            source=T("audio.device_stream.finding.xruns.source", live_max=LIVE_BUFFER_MAX),
        )
    ]


def _burst_findings(bursty: dict[int, float], info: dict[str, Any]) -> list[Finding]:
    live = {b: ms for b, ms in bursty.items() if b <= LIVE_BUFFER_MAX}
    if not live:
        return []
    return [
        Finding(
            "audio.device_bursty",
            Severity.INFO,
            "audio",
            T(
                "audio.device_stream.finding.bursty.message",
                device=info["device"],
                mode=info["mode"],
            ),
            evidence=T(
                "audio.device_stream.finding.bursty.evidence",
                items=[
                    T("audio.device_stream.evidence.bursty", buffer=b, ms=ms)
                    for b, ms in sorted(live.items())
                ],
            ),
            recommendation=T("audio.device_stream.finding.bursty.recommendation"),
            source=T("audio.device_stream.finding.bursty.source", fraction=STREAM_BURST_FRACTION),
        )
    ]
