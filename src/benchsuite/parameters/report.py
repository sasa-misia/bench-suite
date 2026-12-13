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

# Score chart of the dashboard. PCs shown together: the validated colours stay distinguishable
# up to four series. The axis always reaches at least this score, so the reference line (100)
# has context; the longest bar takes this share of the width, the rest is for its number.
DASHBOARD_MAX_PCS = 4
CHART_MIN_SCALE = 120.0
CHART_BAR_PCT = 88.0
