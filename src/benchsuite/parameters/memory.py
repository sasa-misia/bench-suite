"""Parameters of the memory benchmarks (domain `memory`). Values per level: quick / standard / deep."""

# --- memory.bandwidth (STREAM-like, numpy) --------------------------------------------------

# Size of each of the three float64 arrays, MB (10^6 bytes). STREAM rule: each array must be
# at least 4x the total last-level cache (McCalpin, STREAM FAQ "How big should the arrays
# be?"). 128 MB covers LLCs up to 32 MB (every consumer CPU but X3D parts: 96-128 MB, use
# standard/deep). Maintainer decision 2026-12-13.
STREAM_ARRAY_MB = {"quick": 128, "standard": 512, "deep": 1024}

# Timed runs per kernel (STREAM itself uses NTIMES = 10). Quick 5 keeps the domain short.
STREAM_RUNS = {"quick": 5, "standard": 10, "deep": 20}

# Scalar of scale and triad (STREAM uses 3.0).
STREAM_SCALAR = 3.0

# Triad is computed in blocks so the temporary `scalar * c` stays in the L1/L2 cache and the
# DRAM traffic is the 3 arrays STREAM counts (numpy has no fused multiply-add ufunc).
# 65536 float64 = 512 KB per block: fits the L2 of current cores and keeps the Python loop
# overhead (2 ufunc calls per block) under ~2% of a pass. Maintainer decision 2026-12-13.
STREAM_TRIAD_BLOCK = 65536

# STREAM uses three arrays a, b, c (stream.c).
STREAM_ARRAY_COUNT = 3

# Bytes moved per element, counted by the STREAM rules (reads + writes, no write-allocate):
# copy c=a 2 arrays, scale b=s*c 2, add c=a+b 3, triad a=b+s*c 3 (STREAM source, stream.c).
STREAM_ARRAYS_TOUCHED = {"copy": 2, "scale": 2, "add": 3, "triad": 3}

# Timeout of one barrier wait of the STREAM worker processes (start-up included), seconds.
# Maintainer decision 2026-12-13.
STREAM_TIMEOUT_S = 120.0

# --- memory.latency (native probe: C# on Windows, C elsewhere) ----------------------------

# Latency ladder: from 16 KB to 512 MB, this many sizes per doubling. Maintainer decision
# 2026-12-13: 2 per octave resolves every cache level of current CPUs in ~31 points.
LATENCY_MIN_KB = 16
LATENCY_MAX_KB = {"quick": 256 * 1024, "standard": 512 * 1024, "deep": 1024 * 1024}
LATENCY_STEPS_PER_OCTAVE = {"quick": 2, "standard": 2, "deep": 4}

# Minimum measured time per ladder point and repetition, milliseconds, and repetitions (each
# one sample of the metric). Maintainer decision 2026-12-13.
LATENCY_MIN_TIME_MS = {"quick": 40, "standard": 100, "deep": 200}
LATENCY_RUNS = {"quick": 3, "standard": 5, "deep": 7}

# A cache level's latency is read at the largest ladder size not above this share of that
# cache's size, by level. L1/L2: half the cache, so the set fits despite imperfect replacement
# and page-mapping conflicts. L3: a quarter, because on client CPUs it is shared with other
# cores and the iGPU, and with 4 KB pages a set beyond the second-level TLB reach (8 MB on
# Golden Cove: 2048 entries x 4 KB, Intel optimization manual) adds page walks to every access.
# Maintainer decision 2026-12-13.
LATENCY_CACHE_FIT_PCT = {1: 50, 2: 50, 3: 25}

# From this cache level on, the latency is read at the geometric midpoint between the previous
# level's size and the share above, not at the share itself. Measured on the i7-1260P (L2
# 1.25 MB, L3 18 MB; 2 sizes per octave, tests/domains/samples/memprobe_i7-1260p.json): the L3
# plateau is ~26 ns from 2 to 4 MB, but the cliff towards DRAM starts right above it (5.8 MB:
# 77 ns) and moves between runs: later runs on the same machine read 116-212 ns at the point
# picked by the 25% share alone (bound 4.6 MB). The midpoint (here sqrt(1.25 x 4.6) = 2.4 MB ->
# the 2 MB point) is about an octave below the cliff and ~1.6x above the L2, on the plateau.
# Decision of the 2026-12-13 measurement review.
LATENCY_MIDPOINT_FROM_LEVEL = 3

# DRAM latency needs a working set far larger than the last-level cache. Maintainer decision
# 2026-12-13: at 8x the LLC fewer than 1 in 8 accesses can hit it.
LATENCY_DRAM_MIN_LLC_MULTIPLE = 8

# Read bandwidth of the probe: buffer size per run, MB (10^6 bytes in both probes), and
# repetitions. Maintainer decision 2026-12-13: same >= 4x LLC rule as STREAM.
PROBE_READ_BUFFER_MB = {"quick": 256, "standard": 512, "deep": 1024}
PROBE_READ_RUNS = {"quick": 3, "standard": 5, "deep": 7}

# Timeout of the probe, seconds. Maintainer decision 2026-12-13.
PROBE_TIMEOUT_S = 600.0

# --- domain registration --------------------------------------------------------------------

# Position of the domain in plans and reports (system 0, cpu 10, memory 20).
DOMAIN_ORDER = 20

# Estimated minutes per level, for the run plan: measured on an i7-1260P laptop on 2026-12-13
# (quick: bandwidth ~0.1, latency ~0.2) plus margin for process start-up.
EST_MINUTES_BANDWIDTH = {"quick": 0.3, "standard": 1.0, "deep": 2.5}
EST_MINUTES_LATENCY = {"quick": 0.3, "standard": 0.8, "deep": 2.0}

# Linux: nice value asked for the thread that times the latency; ignored on macOS, which has classes.
# Maintainer request 2026-12-29: high, never real-time. -10 is what Windows' high class is to its
# normal one: well above the programs at 0, below the system's own at -20. Assumption: with the
# kernel's autogroup on (most desktops) it counts only among programs of the same session (sched(7)).
LATENCY_NICE = -10
