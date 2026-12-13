"""Test signals and their analysis for the loopback benchmark (pure numpy, unit-tested).

- `exp_sweep`: exponential sine sweep (Farina 2000), the standard excitation for latency and
  impulse-response measurements: its autocorrelation is a sharp peak.
- `estimate_delay`: round-trip delay in samples from the FFT cross-correlation peak.
- `detect_dropouts`: discontinuities in a recorded steady tone, found with the exact
  2nd-order predictor of a sinusoid: x[n] = 2·cos(ω)·x[n-1] - x[n-2]. On a clean tone the
  residual is only noise; a dropped, repeated or zeroed block makes it spike.
"""

from __future__ import annotations

import math

import numpy as np
import numpy.typing as npt

from benchsuite.parameters.audio import (
    DROPOUT_ACTIVE_FRACTION,
    DROPOUT_EDGE_S,
    DROPOUT_MERGE_S,
    DROPOUT_MIN_FRACTION,
    DROPOUT_NOISE_K,
    MAD_TO_SIGMA,
)

Signal = npt.NDArray[np.float64]
DB_PER_DECADE = 20.0


def db_to_amplitude(dbfs: float) -> float:
    return float(10 ** (dbfs / DB_PER_DECADE))


def _fade(x: Signal, rate: int, fade_s: float) -> Signal:
    n = min(len(x) // 2, max(1, round(fade_s * rate)))
    ramp = np.linspace(0.0, 1.0, n)
    y = x.copy()
    y[:n] *= ramp
    y[-n:] *= ramp[::-1]
    return y


def exp_sweep(
    rate: int, seconds: float, f0: float, f1: float, level: float, fade_s: float
) -> Signal:
    t = np.arange(round(rate * seconds)) / rate
    k = math.log(f1 / f0)
    phase = 2 * math.pi * f0 * seconds / k * (np.exp(t * k / seconds) - 1)
    return _fade(level * np.sin(phase), rate, fade_s)


def tone(rate: int, seconds: float, freq: float, level: float, fade_s: float) -> Signal:
    t = np.arange(round(rate * seconds)) / rate
    return _fade(level * np.sin(2 * math.pi * freq * t), rate, fade_s)


def pad(x: Signal, rate: int, before_s: float, after_s: float) -> Signal:
    return np.concatenate([np.zeros(round(before_s * rate)), x, np.zeros(round(after_s * rate))])


def strongest_channel(recorded: npt.NDArray[np.floating]) -> Signal:
    """The input channel with the most energy (the one the cable is plugged into)."""
    data = np.asarray(recorded, dtype=np.float64)
    if data.ndim == 1:
        return data
    return np.asarray(data[:, int(np.argmax(np.sum(data**2, axis=0)))])


def estimate_delay(reference: Signal, recorded: Signal, min_peak_ratio: float) -> int | None:
    """Lag (samples, >= 0) at which `reference` best matches `recorded`; None when the
    correlation peak is not `min_peak_ratio` times above the correlation RMS (no signal)."""
    n = len(reference) + len(recorded)
    size = 1 << (n - 1).bit_length()
    spec = np.fft.rfft(recorded, size) * np.conj(np.fft.rfft(reference, size))
    corr = np.fft.irfft(spec, size)[: len(recorded)]  # non-negative lags only
    rms = float(np.sqrt(np.mean(corr**2)))
    if rms == 0:
        return None
    lag = int(np.argmax(np.abs(corr)))
    if abs(float(corr[lag])) / rms < min_peak_ratio:
        return None
    return lag


def _active_region(x: Signal, rate: int) -> tuple[int, int] | None:
    peak = float(np.max(np.abs(x))) if len(x) else 0.0
    if peak == 0:
        return None
    loud = np.flatnonzero(np.abs(x) > DROPOUT_ACTIVE_FRACTION * peak)
    edge = round(DROPOUT_EDGE_S * rate)
    start, end = int(loud[0]) + edge, int(loud[-1]) - edge
    return (start, end) if end - start > 2 else None


def detect_dropouts(recorded: Signal, freq: float, rate: int) -> list[int]:
    """Sample indices (in `recorded`) where the steady tone is broken, one per event."""
    region = _active_region(recorded, rate)
    if region is None:
        return []
    start, end = region
    seg = recorded[start:end]
    c = 2 * math.cos(2 * math.pi * freq / rate)
    resid = seg[2:] - c * seg[1:-1] + seg[:-2]
    amplitude = math.sqrt(2) * float(np.sqrt(np.mean(seg**2)))
    noise = MAD_TO_SIGMA * float(np.median(np.abs(resid - np.median(resid))))
    threshold = max(DROPOUT_NOISE_K * noise, DROPOUT_MIN_FRACTION * amplitude)
    hits = np.flatnonzero(np.abs(resid) > threshold) + start + 1  # centre sample of the triple
    merge = round(DROPOUT_MERGE_S * rate)
    events: list[int] = []
    last = 0
    for idx in hits.tolist():
        if not events or idx - last > merge:
            events.append(int(idx))
        last = idx
    return events
