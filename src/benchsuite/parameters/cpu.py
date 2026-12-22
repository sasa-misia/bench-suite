"""Parameters of the CPU benchmarks (domain `cpu`). Values per level: quick / standard / deep."""

# --- cpu.compress -------------------------------------------------------------------------

# Seed of the generated corpus: the same bytes on every machine and every run.
# Maintainer decision 2026-12-13.
CORPUS_SEED = 20261213

# Share of the corpus that is text-like (Zipf-distributed words), structured binary (records of
# slowly varying integers/floats, like tables and assets) and incompressible random bytes (like
# already-compressed media). Maintainer decision 2026-12-13: a mix close to a software package
# or a project folder (Silesia corpus: ~50% text/source, ~35% binary/structured, rest media).
CORPUS_TEXT_SHARE_PCT = 50
CORPUS_BINARY_SHARE_PCT = 35
# (the remaining share is random bytes)

# Vocabulary of the text part: number of distinct words, Zipf exponent and word lengths.
# Zipf exponent ~1.1 fits natural-language word frequencies (Piantadosi 2014, "Zipf's word
# frequency law in natural language"). Lengths: maintainer decision 2026-12-13.
CORPUS_VOCABULARY = 20_000
CORPUS_ZIPF_EXPONENT = 1.1
CORPUS_WORD_MIN_LEN = 2
CORPUS_WORD_MAX_LEN = 12
# Bytes per structured record (int32 counter, int32 slowly varying, float64 smooth signal).
CORPUS_RECORD_BYTES = 16

# Size of the zlib corpus and of the (slower) lzma corpus, MB (10^6 bytes) per process.
# Maintainer decision 2026-12-13: each timed pass ~0.2-1 s on a 2022 laptop core.
ZLIB_CORPUS_MB = {"quick": 8, "standard": 16, "deep": 32}
LZMA_CORPUS_MB = {"quick": 1, "standard": 2, "deep": 4}

# zlib level 6 is zlib's default (zlib manual, Z_DEFAULT_COMPRESSION). lzma preset 6 is the xz
# default (xz(1) man page) used by package managers and tar.xz archives.
ZLIB_LEVEL = 6
LZMA_PRESET = 6

# Decompression is ~10x faster than compression: repeat it to get a timed pass of similar length.
# Maintainer decision 2026-12-13.
DECOMPRESS_REPEATS = {"quick": 4, "standard": 6, "deep": 8}

# Timed runs per operation (plus one warm-up). Maintainer decision 2026-12-13: quick 3 short
# runs, standard 5, deep 7 (docs/adding-a-benchmark.md: >= 3 at standard).
COMPRESS_RUNS = {"quick": 3, "standard": 5, "deep": 7}

# All-cores pass: tasks per process, handed out one at a time. A pass does 3 times the
# work of one task each, enough for a core twice as fast to do about twice the work.
# Maintainer decision 2026-12-22.
COMPRESS_TASKS_PER_PROCESS = 3

# --- cpu.7zip -----------------------------------------------------------------------------

# Dictionary size exponent (-md<N>: 2^N bytes). 22 (4 MB) keeps the 32-bit 7zr.exe well inside
# its 4 GB address space with 16+ threads; 24 (16 MB) is closer to real archives (7-Zip's own
# benchmark ladder runs 22..25). Maintainer decision 2026-12-13.
SEVENZIP_DICT_LOG2 = {"quick": 22, "standard": 24, "deep": 24}

# Passes of `7z b <passes>`: each pass is one sample (7-Zip times each pass over several
# seconds). Quick takes one pass per mode: the tool's frequency/thread calibration already
# makes one 7-Zip call ~15-30 s. Maintainer decision 2026-12-13.
SEVENZIP_PASSES = {"quick": 1, "standard": 3, "deep": 5}

# Timeout of one 7-Zip benchmark call, seconds. Maintainer decision 2026-12-13: a 5-pass
# multi-thread run at -md24 takes ~3 min on a 4-core laptop.
SEVENZIP_TIMEOUT_S = 900.0

# --- cpu.blas -----------------------------------------------------------------------------

# Square matrix size of the matmul. Must be large enough that the BLAS runs at its compute
# peak (n >= ~1000 on desktop CPUs), small enough for quick runs. Maintainer decision
# 2026-12-13.
BLAS_MATRIX_N = {"quick": 1536, "standard": 2048, "deep": 3072}

# Minimum duration of one timed sample: matmuls are repeated until it is reached.
# Maintainer decision 2026-12-13: >= 0.5 s smooths timer and turbo jitter.
BLAS_MIN_SAMPLE_S = {"quick": 0.5, "standard": 1.0, "deep": 2.0}
BLAS_RUNS = {"quick": 3, "standard": 5, "deep": 7}

# Seed of the random matrices. Maintainer decision 2026-12-13.
BLAS_SEED = 7

# --- cpu.sustained ------------------------------------------------------------------------

# Duration of the all-core sustained load, seconds. Quick is only used when the benchmark is
# selected explicitly (min_level is standard). Standard 60 s covers Intel's default PL2 boost
# window (Tau = 28 s, Intel 12th gen datasheet vol. 1, "Package Power Control"); deep 300 s
# reaches thermal steady state of a laptop chassis. Maintainer decision 2026-12-13.
SUSTAINED_DURATION_S = {"quick": 20.0, "standard": 60.0, "deep": 300.0}

# Idle pause before the load: the tests before it heated the CPU, and "initial" must be the speed
# of a CPU that is not already throttling. Maintainer decision 2026-12-22 (assumption: enough for
# the clock to recover, not to cool the whole chassis).
SUSTAINED_COOLDOWN_S = 30.0

# Sampling interval of the throughput curve, seconds. Maintainer decision 2026-12-13.
SUSTAINED_SAMPLE_S = 1.0

# Seconds discarded at the start (process start, first page faults) before the "initial"
# window, and length of the initial window. Maintainer decision 2026-12-13.
SUSTAINED_SETTLE_S = 2.0
SUSTAINED_INITIAL_WINDOW_S = 5.0

# Kernel run by each worker: FP64 matmul of this size, one BLAS thread per process. 192^3 FP64
# fits a 1.25 MB L2 (3 x 295 KB) so the load is compute-bound (AVX2/FMA heat), not memory-bound.
# Maintainer decision 2026-12-13.
SUSTAINED_MATRIX_N = 192

# Drop from initial to sustained throughput above which the CPU is throttling beyond its
# designed boost-to-long-term power transition. Mobile Intel P-series: PL2 64 W -> PL1 28 W
# (Intel 12th gen datasheet). Power ~ f^3 (P = C V^2 f with V ~ f), so 64/28 W gives
# (64/28)^(1/3) = 1.32x clock, i.e. a ~24% drop by design. Maintainer decision 2026-12-13:
# warn above 30%.
SUSTAINED_DROP_WARN_PCT = 30.0

# Variation of the sustained phase (coefficient of variation of the per-second throughput)
# above which the clock oscillates (thermal throttling cycles). Maintainer decision 2026-12-13:
# a stable power limit keeps it under ~3%; 8% means repeated hard throttling.
SUSTAINED_OSCILLATION_WARN_CV_PCT = 8.0

# Extra time allowed for worker start-up and shut-down, seconds. Maintainer decision 2026-12-13.
SUSTAINED_STARTUP_TIMEOUT_S = 60.0

# Polling interval while waiting for the workers to start, seconds. Maintainer decision
# 2026-12-13.
SUSTAINED_POLL_S = 0.05

# Seed of the workers' matrices (worker i uses seed + i). Maintainer decision 2026-12-13.
SUSTAINED_SEED = 11

# Progress message every this many samples. Maintainer decision 2026-12-13.
SUSTAINED_PROGRESS_EVERY = 10

# --- domain registration --------------------------------------------------------------------

# Position of the domain in plans and reports (system 0, cpu 10, memory 20).
DOMAIN_ORDER = 10

# Estimated minutes per level, for the run plan: measured on an i7-1260P laptop on 2026-12-13
# (quick: compress 0.5-0.9, 7zip 0.8, blas 0.2) plus margin.
# compress since 0.3.0: quick 0.8-1.0 measured on 2026-12-22, the others scaled, not measured.
EST_MINUTES_COMPRESS = {"quick": 1.2, "standard": 3.0, "deep": 6.0}
EST_MINUTES_SEVENZIP = {"quick": 1.0, "standard": 3.0, "deep": 5.0}
EST_MINUTES_BLAS = {"quick": 0.3, "standard": 0.6, "deep": 1.0}
EST_MINUTES_SUSTAINED = {"quick": 1.0, "standard": 1.7, "deep": 5.8}

# Size of 7zr.exe 26.06 (600 064 bytes, GitHub release asset `size`), MB.
SEVENZIP_WINDOWS_SIZE_MB = 0.6

# Decimals kept in the smooth signal of the structured-binary corpus part: real measured data
# carries limited precision; full float64 noise would make that part incompressible.
# Maintainer decision 2026-12-13.
CORPUS_SIGNAL_DECIMALS = 6

# Download size of the Linux/macOS 7-Zip 26.06 .tar.xz archives (GitHub release assets,
# 2026-12-13); used only for the download plan shown to the user.
SEVENZIP_UNIX_SIZE_MB = 1.6
