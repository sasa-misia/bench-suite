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
# confidence intervals say it is significant. Maintainer decision 2026-12-13: run-to-run
# variation of consumer PCs (boost clocks, background tasks) is routinely 2-3%.
NOISE_FLOOR_PCT = 3.0
