"""audio.loopback (opt-in): round-trip latency and dropouts through a physical loopback cable.

Requires an output of the interface cabled to one of its inputs (--audio-loopback). This is the
only benchmark that makes sound: a short sweep at -12 dBFS and a steady tone.
"""

from __future__ import annotations

import statistics
from typing import Any

import numpy as np

from benchsuite.core.context import Context
from benchsuite.core.i18n import T
from benchsuite.core.model import BenchSkipped, Better, Finding, Metric, Outcome, Severity
from benchsuite.domains.audio import devices, signals
from benchsuite.parameters.audio import (
    DROPOUT_MIN_FRACTION,
    DROPOUT_NOISE_K,
    DROPOUT_SECONDS,
    DROPOUT_TONE_HZ,
    LOOPBACK_BLOCKSIZE,
    LOOPBACK_FADE_S,
    LOOPBACK_LEVEL_DBFS,
    LOOPBACK_MIN_PEAK_RATIO,
    LOOPBACK_REPEATS,
    LOOPBACK_SILENCE_S,
    LOOPBACK_SWEEP_F0_HZ,
    LOOPBACK_SWEEP_F1_HZ,
    LOOPBACK_SWEEP_S,
    MS_PER_S,
)


def _playrec(
    sd: Any,
    x: np.ndarray[Any, Any],
    ins: devices.Endpoint,
    outs: devices.Endpoint,
    mode: devices.Mode,
) -> np.ndarray[Any, Any]:
    stereo = np.repeat(x[:, None], min(2, outs.channels), axis=1).astype(np.float32)
    recorded = sd.playrec(
        stereo,
        samplerate=mode.rate,
        channels=min(2, ins.channels),
        device=(ins.index, outs.index),
        blocksize=LOOPBACK_BLOCKSIZE,
        dtype="float32",
        latency="low",
        extra_settings=(mode.extra, mode.extra),
        blocking=True,
    )
    return np.asarray(recorded)


def run(ctx: Context) -> Outcome:
    sd = devices.load_sounddevice()
    outs = devices.find(sd, ctx.options.audio_device, "output")
    ins = devices.find(sd, ctx.options.audio_device, "input", host_api=outs.host_api)
    mode, rejected = devices.pick_mode(sd, [(outs, "output"), (ins, "input")], channels=2)
    level = signals.db_to_amplitude(LOOPBACK_LEVEL_DBFS)
    sweep = signals.exp_sweep(
        mode.rate,
        LOOPBACK_SWEEP_S,
        LOOPBACK_SWEEP_F0_HZ,
        LOOPBACK_SWEEP_F1_HZ,
        level,
        LOOPBACK_FADE_S,
    )
    played = signals.pad(sweep, mode.rate, LOOPBACK_SILENCE_S, LOOPBACK_SILENCE_S)
    repeats = ctx.param(LOOPBACK_REPEATS)
    ctx.progress(
        T("audio.loopback.progress.latency", repeats=repeats, output=outs.name, input=ins.name)
    )
    lags: list[int] = []
    for _ in range(repeats):
        rec = signals.strongest_channel(_playrec(sd, played, ins, outs, mode))
        lag = signals.estimate_delay(played, rec, LOOPBACK_MIN_PEAK_RATIO)
        if lag is None:
            raise BenchSkipped(T("audio.loopback.skip.no_signal"))
        lags.append(lag)
    ms = [lag / mode.rate * MS_PER_S for lag in lags]
    seconds = ctx.param(DROPOUT_SECONDS)
    ctx.progress(T("audio.loopback.progress.dropouts", tone_hz=DROPOUT_TONE_HZ, seconds=seconds))
    tone = signals.pad(
        signals.tone(mode.rate, seconds, DROPOUT_TONE_HZ, level, LOOPBACK_FADE_S),
        mode.rate,
        LOOPBACK_SILENCE_S,
        LOOPBACK_SILENCE_S,
    )
    rec = signals.strongest_channel(_playrec(sd, tone, ins, outs, mode))
    events = signals.detect_dropouts(rec, DROPOUT_TONE_HZ, mode.rate)
    note = T(
        "audio.loopback.note",
        host_api=outs.host_api,
        mode=mode.label,
        rate=mode.rate,
        block=LOOPBACK_BLOCKSIZE,
    )
    metrics = [
        Metric.of(
            "roundtrip_ms", T("audio.loopback.metric.roundtrip"), "ms", Better.LOWER, ms, note
        ),
        Metric.of(
            "roundtrip_samples",
            T("audio.loopback.metric.roundtrip"),
            "samples",
            Better.LOWER,
            [float(v) for v in lags],
            note,
        ),
        Metric.of(
            "dropouts",
            T("audio.loopback.metric.dropouts", seconds=seconds),
            "count",
            Better.LOWER,
            len(events),
            note,
        ),
    ]
    positions = [round(i / mode.rate * MS_PER_S) for i in events]
    info = {
        "device": f"{outs.name} > {ins.name}",  # compared only with the same device
        "output": outs.name,
        "input": ins.name,
        "host_api": outs.host_api,
        "mode": mode.label,
        "rate": mode.rate,
        "rejected_modes": rejected,
        "lags_samples": lags,
        "latency_stdev_ms": statistics.stdev(ms) if len(ms) > 1 else None,
        "dropout_positions_ms": positions,
        "workload": {
            "sample_rate": mode.rate,
            "block": LOOPBACK_BLOCKSIZE,
            "repeats": repeats,
            "sweep_s": LOOPBACK_SWEEP_S,
            "sweep_f0_hz": LOOPBACK_SWEEP_F0_HZ,
            "sweep_f1_hz": LOOPBACK_SWEEP_F1_HZ,
            "level_dbfs": LOOPBACK_LEVEL_DBFS,
            "tone_hz": DROPOUT_TONE_HZ,
            "tone_s": seconds,
        },
    }
    findings = []
    if events:
        findings.append(
            Finding(
                "audio.loopback_dropouts",
                Severity.WARNING,
                "audio",
                T("audio.loopback.finding.dropouts.message"),
                evidence=T(
                    "audio.loopback.finding.dropouts.evidence",
                    count=len(events),
                    seconds=seconds,
                    positions=positions[:10],
                ),
                recommendation=T("audio.loopback.finding.dropouts.recommendation"),
                source=T(
                    "audio.loopback.finding.dropouts.source",
                    noise_k=DROPOUT_NOISE_K,
                    fraction=DROPOUT_MIN_FRACTION,
                ),
            )
        )
    return Outcome(metrics=metrics, info=info, findings=findings)
