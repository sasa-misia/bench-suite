"""Parameters of the `data` domain (analytics SQL, dataframes, classic ML, FFT).

Sizes are chosen so that each benchmark stays within the level's time budget on a 2022 laptop
(i7-1260P, 16 GB): measured 2026-12-13 during development, maintainer decision.
"""

# --- data.tpch -------------------------------------------------------------------------------
# TPC-H scale factor: SF 1 = ~1 GB of raw data (TPC-H spec 2.18, clause 4.1.3). SF 10 needs
# ~10 GB of disk in the work folder and several GB of RAM. Maintainer decision 2026-12-13.
TPCH_SCALE_FACTOR = {"quick": 0.1, "standard": 1.0, "deep": 10.0}

# The 22 TPC-H queries (TPC-H spec 2.18, clause 2.4), run with DuckDB's `PRAGMA tpch(n)`.
TPCH_QUERIES = 22

# Passes over the 22 queries after one warm-up pass (doc: >= 3 runs at standard).
TPCH_RUNS = {"quick": 3, "standard": 3, "deep": 3}

# DuckDB extensions (tpch) are downloaded by DuckDB itself into this folder under
# `.bench/cache/` so nothing lands in the user's home (~/.duckdb).
DUCKDB_EXTENSION_SUBDIR = "duckdb-extensions"

# --- data.dataframe --------------------------------------------------------------------------
# Rows of the generated fact table. 5 M rows x 6 columns ~ 200 MB in memory: a typical
# medium CSV/Parquet export. Maintainer decision 2026-12-13.
DATAFRAME_ROWS = {"quick": 5_000_000, "standard": 20_000_000, "deep": 50_000_000}

# Distinct keys of the group-by and rows of the dimension table joined to the facts
# (a customer table: 1 row per key). Maintainer decision 2026-12-13.
DATAFRAME_KEYS = {"quick": 100_000, "standard": 400_000, "deep": 1_000_000}

# Distinct categories (low-cardinality string column, e.g. country/product line).
DATAFRAME_CATEGORIES = 64

# Shape of the generated columns (an orders table): quantity 1..99, price lognormal
# (mu, sigma) ~ median 20, discount 0..30%, timestamps over one year. The filter keeps orders
# with a discount below 20% (~2/3 of the rows). Maintainer decision 2026-12-13.
DATAFRAME_MAX_QUANTITY = 100
DATAFRAME_PRICE_LOGNORMAL = (3.0, 1.0)
DATAFRAME_MAX_DISCOUNT = 0.3
DATAFRAME_FILTER_DISCOUNT = 0.2
DATAFRAME_TIME_SPAN_S = 365 * 24 * 3600

DATAFRAME_RUNS = {"quick": 3, "standard": 3, "deep": 5}

# Seed of the generated dataset: same data on every machine.
DATA_SEED = 20261213

# Memory sampler period for the peak-RSS measurement, seconds (fast enough to catch a
# stage lasting a few hundred ms). Maintainer decision 2026-12-13.
RSS_SAMPLE_S = 0.02

# --- data.ml ---------------------------------------------------------------------------------
# Samples x features of make_classification. 50 features, 20 informative: a mid-size tabular
# problem (scikit-learn's own HistGradientBoosting benchmark uses 1e5-1e7 samples).
ML_SAMPLES = {"quick": 50_000, "standard": 200_000, "deep": 1_000_000}
ML_FEATURES = 50
ML_INFORMATIVE = 20
# Share of the samples held out to measure prediction throughput and accuracy.
ML_TEST_FRACTION = 0.2

# HistGradientBoostingClassifier boosting iterations (scikit-learn default max_iter=100);
# early stopping off so every machine does the same work.
HGB_MAX_ITER = 100

# RandomForestClassifier: trees, depth cap (unbounded trees on 200k samples take minutes) and
# the share of samples it trains on. Maintainer decision 2026-12-13.
RF_TREES = 50
RF_MAX_DEPTH = 16
RF_SAMPLE_FRACTION = 0.5

ML_RUNS = {"quick": 3, "standard": 3, "deep": 3}

# --- data.fft --------------------------------------------------------------------------------
# 1D complex transform length = 2**FFT_1D_LOG2 (2**22 = 4 M points, 64 MB complex128: larger
# than any CPU cache, as in long audio/radio-signal processing).
FFT_1D_LOG2 = {"quick": 22, "standard": 22, "deep": 24}
# 2D complex transform side (4096 x 4096 = a 16-megapixel image).
FFT_2D_SIDE = {"quick": 2048, "standard": 4096, "deep": 4096}
# Transforms per sample (the sample is their mean time) and samples.
FFT_REPS = {"quick": 3, "standard": 5, "deep": 10}
FFT_RUNS = {"quick": 3, "standard": 5, "deep": 7}
# FLOP count convention for a complex FFT of N points: 5 N log2(N) (FFTW benchFFT,
# https://www.fftw.org/speed/method.html). Same convention for multi-dimensional transforms
# with N = total number of points.
FFT_FLOPS_PER_NLOGN = 5.0
