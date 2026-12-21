"""Tunables of the `audio` domain (real-time audio production), per level where it matters."""

# --- shared -------------------------------------------------------------------------------
# Sample rate of every test: 48 kHz is the default of video/game/DAW projects and of most
# USB interfaces' Windows drivers (AES17 / EBU R128 practice). Maintainer decision 2026-12-13.
SAMPLE_RATE = 48_000

# Buffer sizes a DAW user records and plays live instruments with: up to 256 samples
# (5.3 ms at 48 kHz) the round trip stays below ~12 ms, the usual playability limit for
# monitoring through plug-ins (Lester & Boley, AES 2007, "The effects of latency on live sound
# monitoring": latency becomes noticeable at 10-15 ms). Findings fire at or below these sizes.
LIVE_BUFFER_MAX = 256
LOW_LATENCY_BUFFER_MAX = 128

# --- audio.dsp_rt (native probe in C, the same on Windows, Linux, macOS) ----------------------
# Buffer ladder in samples: the sizes offered by ASIO control panels (RME, Focusrite).
DSP_BUFFERS = (32, 64, 128, 256, 512, 1024)
# Seconds of callbacks per buffer size and the minimum count (p99.9 needs >= 1000 samples to
# be more than the maximum; at 1024 samples 1 s is only 47 callbacks).
DSP_LADDER_SECONDS = {"quick": 2.0, "standard": 4.0, "deep": 15.0}
DSP_LADDER_MIN_CALLBACKS = {"quick": 200, "standard": 400, "deep": 1000}
# Fixed DSP load of the ladder, % of the buffer duration on one core: a comfortable project
# (DAW meters at ~40%), so a miss comes from latency spikes, not from lack of CPU.
# Maintainer decision 2026-12-13.
DSP_LOAD_PCT = 40.0
# The ladder load is calibrated on the ladder thread itself (pinned to one P-core), before each
# buffer size, with paced callbacks like the measured ones: a hot back-to-back calibration ran
# at 55-63% instead of 40% on the i7-1260P (measured 2026-12-13). Seconds and minimum count of
# paced callbacks per calibration round, and rounds (each corrects the stage count by the
# ratio target / measured median; 3 rounds converge within a few % when the clock is stable).
DSP_LADDER_CALIB_SECONDS = 0.3
DSP_LADDER_CALIB_MIN_CALLBACKS = 30
DSP_LADDER_CALIB_ROUNDS = 3
# During the ladder the load is held at the target: every TRACK_WINDOW callbacks the stage
# count is corrected by target / window median, limited to a factor MAX_STEP per window (the
# clock of a laptop P-core moved by +-25% within seconds, measured 2026-12-13; a bounded slow
# step keeps one preempted window from halving the work).
DSP_LADDER_TRACK_WINDOW = 50
DSP_LADDER_TRACK_MAX_STEP = 1.1
# Achieved mean load (mean processing time / period) further than this many percentage points
# from DSP_LOAD_PCT is reported (busy or throttling machine: the misses are not at the nominal
# load). 10 points = a quarter of the target. Maintainer decision 2026-12-13.
DSP_LOAD_TOLERANCE_PCT = 10.0
# Buffers of the parallel-chains search: the live sizes a DAW user needs.
DSP_CHAIN_BUFFERS = (64, 128, 256)
# Duration of one trial of the chains search, seconds, and minimum callbacks per trial.
DSP_CHAIN_SECONDS = {"quick": 0.3, "standard": 0.6, "deep": 2.0}
DSP_CHAIN_MIN_CALLBACKS = {"quick": 100, "standard": 200, "deep": 600}
# A track count is "sustained" when the 99th percentile of the callback completion time stays
# within this share of the buffer period: DAW vendors advise keeping the meter below ~80%
# (Steinberg "ASIO-Guard"/performance meter docs; Ableton "CPU load meter" manual).
DSP_BUDGET_PCT = 80.0
# One track = this many biquad + soft-clip stages per sample (≈ a channel strip with EQ,
# compressor and a 4x-oversampled saturator). Fixed work, so faster PCs sustain more tracks.
DSP_TRACK_STAGES = 32
DSP_MAX_TRACKS = 16_384
# Binary search stops when the bracket is narrower than this share of the result.
DSP_SEARCH_RESOLUTION_PCT = 5.0
# Timer jitter test: 1 ms wake-ups (the period of the finest Windows audio engine cadence).
DSP_JITTER_PERIOD_US = 1000
DSP_JITTER_COUNT = {"quick": 2000, "standard": 5000, "deep": 20_000}
# DPC/ISR counters: idle baseline length and sampling interval.
DSP_DPC_BASELINE_S = {"quick": 3.0, "standard": 5.0, "deep": 10.0}
DSP_DPC_INTERVAL_MS = 250
# Independent repetitions of ladder + chains (>= 3 at standard: see docs/adding-a-benchmark.md).
DSP_RUNS = {"quick": 1, "standard": 3, "deep": 5}
DSP_CALIBRATION_REPS = 31
# Time allowed to the probe: the longer of a floor and its expected duration (computed from the
# parameters above, `dsp_rt.expected_seconds`) times a margin. The fixed 900 s stopped a deep run
# on a 16-core laptop (2026-12-15): more tracks, more search trials. The floor keeps the quick
# and standard levels as they were; the margin covers calibration, DPC sampling and start-up,
# which the estimate leaves out. Maintainer decision 2026-12-15.
DSP_PROBE_TIMEOUT_S = 900.0
# Linux: SCHED_FIFO priority asked for the audio threads, the default of PipeWire's module-rt
# (rt.prio = 88, PipeWire source src/modules/module-rt.c). Refused without the rtprio limit
# (e.g. membership of the `audio` or `pipewire` group): the run goes on and says so.
DSP_RT_PRIORITY = 88
DSP_PROBE_TIMEOUT_MARGIN = 1.5

# Findings of audio.dsp_rt.
# Timer wake-up lateness (p99.9) above this is a risk for small buffers: 500 µs is ~40% of a
# 64-sample buffer at 48 kHz (1333 µs). Maintainer decision 2026-12-13.
TIMER_LATE_WARN_US = 500.0
# % DPC or % Interrupt time on a single CPU (one 250 ms sample) above this means a driver
# holds that core for long stretches; an idle, well-behaved PC stays near 1%. Resplendence
# LatencyMon and the Microsoft "DPC/ISR analysis" guidance treat sustained values of a few
# percent per core as a driver problem. Maintainer decision 2026-12-13.
DPC_CPU_WARN_PCT = 10.0
DPC_TOTAL_WARN_PCT = 2.0

# --- audio.driver_latency (Windows, administrator: kernel trace) ---------------------------
# Trace length per level, cut into windows of the same length at every level (the worst call
# of a window grows with its length): each window gives one worst DPC and ISR, so the result has
# repeated observations (quick 5, standard 15, deep 60; the probe takes up to 64). Maintainer
# decision 2026-12-20, window fixed after the measurement review 2026-12-21.
DRIVER_TRACE_SECONDS = {"quick": 10.0, "standard": 30.0, "deep": 120.0}
DRIVER_WINDOW_S = 2.0
# Seconds traced but left out before the first window: the switch back from the administrator
# prompt's secure desktop redraws the screen (the first window had ~40% more events).
DRIVER_SETTLE_S = 1.0
# One DPC or ISR running longer than this stalls the audio thread on that core for as long:
# the same budget as TIMER_LATE_WARN_US (~40% of a 64-sample buffer at 48 kHz).
# Microsoft's driver guidance asks for far less (DPCs under 100 us, ISRs under 25 us: "well
# behaved"); this is the limit where audio is affected, not where a driver misbehaves.
DRIVER_EXEC_WARN_US = TIMER_LATE_WARN_US
# Execution times counted per driver: the warning threshold, then 1 and 2 ms (a 48- and a
# 96-sample buffer at 48 kHz, where a single call alone misses the deadline).
DRIVER_OVER_US = (DRIVER_EXEC_WARN_US, 1000.0, 2000.0)
# Name of the kernel trace session: ours only, so a leftover can be stopped by name.
DRIVER_TRACE_SESSION = "bench-suite-driver-latency"
DRIVER_TRACE_TIMEOUT_MARGIN_S = 60.0  # start, module list, stop: seconds beyond the trace
DRIVER_TRACE_STOP_TIMEOUT_S = 30.0  # stopping a leftover session takes well under a second
DRIVER_TABLE_ROWS = 15  # drivers kept in the result, slowest first
# Modules that run the DPCs and interrupts of the drivers they host (KMDF, NDIS, Storport, the
# kernel itself): the time is real, but the driver to blame is one of their clients.
DRIVER_HOST_MODULES = frozenset(
    {"wdf01000.sys", "ndis.sys", "storport.sys", "ataport.sys", "ntoskrnl.exe", "hal.dll"}
)
SECONDS_PER_MIN = 60.0

# --- audio.device_stream (portable, sounddevice) -------------------------------------------
STREAM_BUFFERS = {
    "quick": (64, 128, 256, 512),
    "standard": (32, 64, 128, 256, 512, 1024),
    "deep": (32, 64, 128, 256, 512, 1024),
}
STREAM_SECONDS = {"quick": 3.0, "standard": 6.0, "deep": 20.0}
STREAM_RUNS = {"quick": 1, "standard": 3, "deep": 3}
# DSP load inside the Python callback, % of the buffer period. Lower than the native probe:
# the Python callback has its own overhead (GIL, cffi) that a C++ host does not have.
STREAM_LOAD_PCT = 25.0
# FIR filter used as the callback's DSP: taps of a typical linear-phase EQ band.
STREAM_FIR_TAPS = 64
STREAM_CALIBRATION_REPS = 50
# Suggested host latency = this many buffers (double buffering, like an ASIO driver).
STREAM_LATENCY_BUFFERS = 2
# Callbacks in the first seconds are ignored: PortAudio primes the output buffers with a burst
# of callbacks and some drivers underflow once while starting. Maintainer decision 2026-12-13.
STREAM_SETTLE_S = 0.5
# Callbacks arrive "in bursts" when the median time between them is below this share of the
# nominal period: the host/driver fills several buffers per wake-up (seen with WASAPI via
# PortAudio on Realtek/Intel SST), so the requested buffer is not the real cadence.
STREAM_BURST_FRACTION = 0.5
# Extra callbacks allocated beyond the nominal count (hosts may call with smaller blocks).
STREAM_CAPACITY_FACTOR = 4

# --- audio.loopback (opt-in: output cabled to input) ---------------------------------------
# Exponential sine sweep (Farina, AES 108th Convention 2000, "Simultaneous measurement of
# impulse response and distortion with a swept-sine technique").
LOOPBACK_SWEEP_S = 0.5
LOOPBACK_SWEEP_F0_HZ = 50.0
LOOPBACK_SWEEP_F1_HZ = 16_000.0
LOOPBACK_SILENCE_S = 0.5  # before and after the sweep: room for the round trip
LOOPBACK_FADE_S = 0.005
# -12 dBFS keeps line inputs far from clipping. Maintainer decision 2026-12-13.
LOOPBACK_LEVEL_DBFS = -12.0
# Repetitions of the latency measurement (spec: >= 10).
LOOPBACK_REPEATS = {"quick": 10, "standard": 20, "deep": 50}
LOOPBACK_BLOCKSIZE = 128
# Cross-correlation peak / correlation RMS below this = no signal came back (cable missing).
# White noise gives a ratio of ~5 at its maximum over 10^5 lags. Maintainer decision.
LOOPBACK_MIN_PEAK_RATIO = 12.0
# Dropout test: a steady tone. A lost or repeated block of N samples shifts the tone's phase by
# f·N/rate cycles; a block that is a whole number of periods would be invisible. 4285.7 Hz keeps
# that shift >= 0.14 cycle for every common block (2..1024, 48..1440 incl. 441/480/960) and a
# single skipped sample still changes the waveform by >= 15% of its amplitude (ω²/2 at 48 kHz).
# Found by exhaustive search over 2.5-5 kHz in 0.1 Hz steps, maintainer decision 2026-12-13.
DROPOUT_TONE_HZ = 4285.7
DROPOUT_SECONDS = {"quick": 10.0, "standard": 30.0, "deep": 120.0}
# Detector: residual of the 2nd-order sinusoid predictor above max(k·noise σ, fraction·A).
DROPOUT_NOISE_K = 8.0
DROPOUT_MIN_FRACTION = 0.02
DROPOUT_MERGE_S = 0.01  # residual spikes closer than this are one event
DROPOUT_ACTIVE_FRACTION = 0.5  # the tone region: |x| above this share of the peak
DROPOUT_EDGE_S = 0.05  # ignored at both ends (fades, stream start/stop)
MAD_TO_SIGMA = 1.4826  # normal-consistent median absolute deviation (Rousseeuw & Croux 1993)

# Unit conversions (not tunables; named so the logic carries no bare literals).
MS_PER_S = 1000.0
US_PER_S = 1_000_000.0
