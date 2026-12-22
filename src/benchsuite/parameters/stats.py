"""Statistical parameters used to summarise samples and to judge differences between runs."""

# Target coverage of the confidence interval of the median. Order statistics are discrete:
# the interval actually used has coverage >= this when the sample allows it (n >= 6), else it
# is (min, max) with its real coverage (n=5: 93.75%, n=3: 75%), which the report shows.
# Source: Conover, "Practical Nonparametric Statistics", 3rd ed., §3.2 (quantile CIs).
CI_LEVEL = 0.95

# Spread shown for series (observations inside one measurement): 5th-95th percentile.
SERIES_RANGE_PCT = (5.0, 95.0)

# Coefficient of variation above which a metric of repeats is flagged "unstable" in the report.
# Maintainer decision 2026-12-13: 5% is the usual noise ceiling accepted by SPEC-style runs;
# above it the machine was busy or throttling and the median is less trustworthy.
UNSTABLE_CV_PCT = 5.0

# Smallest relative difference reported as a real change between two runs, even when the
# confidence intervals say it is significant: those only see the variation inside one run. It was
# 3% until 0.3.0, too optimistic for a PC in use: two identical quick runs one after the other
# on a laptop (2026-12-22) differ by a median of 15% (14 metrics of the 2 tests that were not
# excluded as busy), two runs two days apart by 24% (117 metrics, 2026-12-13/15). 10% is a
# compromise, not a guarantee: smaller real changes need repeated runs on an idle PC.
NOISE_FLOOR_PCT = 10.0

# CPU used by other programs just before a test above which its numbers are not compared: they
# describe those programs too. From QUIET_CPU_PCT to here the report only warns. Maintainer
# decision 2026-12-22: 20% is 3 of 16 threads; between 10% and 20% are up to 18 of the 30 tests
# of a saved quick run, too many to drop.
BUSY_NOT_COMPARED_PCT = 20.0

# Sizes of two workloads that count as the same: a disk test 5% shorter ends in the same part of
# the disk's cache. Maintainer decision 2026-12-22.
WORKLOAD_SIZE_TOLERANCE_PCT = 5.0

# The report says that a PC was in another state when the control measure (core/control.py) of
# two of its runs differs by more than CONTROL_SHIFT_PCT, as the median over at least
# CONTROL_MIN_TESTS tests that were not too busy in either run. Single readings on a laptop in use
# spread over 24-29% (8 tests with under 10% background CPU, 2026-12-22): fewer tests, or a lower
# threshold, would report noise. Maintainer decision 2026-12-22.
CONTROL_SHIFT_PCT = 15.0
CONTROL_MIN_TESTS = 6
