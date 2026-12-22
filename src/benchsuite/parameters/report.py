"""Layout limits of the reports (how much is shown; run.json always keeps everything)."""

# Maintainer decision 2026-12-13: enough to read a benchmark at a glance without walls of text.
MAX_INFO_ITEMS = 12  # scalar details shown per benchmark
MAX_TABLE_ROWS = 40  # rows of an info table
MAX_TABLE_COLS = 9  # columns of an info table

# Comparison folder name: at most this many runs named, each name cut to this length.
COMPARISON_NAMED_RUNS = 3
COMPARISON_NAME_CHARS = 24

# Longest run label kept in folder names (characters).
LABEL_MAX_CHARS = 48

# Terminal help (`bench help`): longest line, and width of the column with the names.
# Maintainer decision 2026-12-13: readable on an 80-120 column terminal.
HELP_MAX_WIDTH = 100
HELP_NAME_WIDTH = 26

# Score grid of the dashboards (one row per PC). Maintainer request 2026-12-20: every PC of the
# studio visible at once; past this many other PCs a run report says how many it left out.
REPORT_OTHER_PCS = 8
# Each column's bars reach at least this score, so the reference tick (100) has context.
CHART_MIN_SCALE = 120.0
# Worst problems listed on each PC's card (the rest are in its report).
PC_TOP_PROBLEMS = 3
# An info value longer than this (characters) is a note: listed under "details", not inline.
INFO_NOTE_CHARS = 60
# Biggest differences listed per PC in a comparison, each way (worse, better).
COMPARE_TOP_DELTAS = 3
# Values shown on the closed row of a test, the rest when it is opened. Assumption: a benchmark
# lists its headline metrics first (rule in docs/adding-a-benchmark.md since this change).
TEST_ROW_METRICS = 2

# Metrics derived from others of the same test, which are scored themselves: neutral since 0.3.0
# and treated as such in older runs too, where they are stored as better higher or lower.
NEUTRAL_METRICS = frozenset(
    {
        ("cpu.sustained", "drop"),
        ("gpu.sustained", "drop_pct"),
        ("cpu.compress", "speedup_nt"),
        ("cpu.7zip", "speedup_nt"),
        ("dev.compile_c", "lua_scaling"),
    }
)
