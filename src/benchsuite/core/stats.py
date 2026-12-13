"""Sample statistics: robust summaries, confidence intervals, and significance of differences.

Two kinds of samples:
- **repeats** (default): independent repetitions of the same measurement. The headline is the
  median, with a distribution-free 95% confidence interval of the median (order statistics), so
  the interval always belongs to the value shown; CV flags unstable runs.
- **series**: observations inside one measurement (pings, per-second throughput, frame
  windows). They are autocorrelated, so no confidence interval is claimed and comparisons use
  only the noise floor; the spread is shown as the 5th–95th percentile range.

Pure functions, standard library only, unit-tested against hand-computed values.
"""

from __future__ import annotations

import math
import statistics
from collections.abc import Sequence
from dataclasses import dataclass

from benchsuite.parameters.stats import (
    CI_LEVEL,
    NOISE_FLOOR_PCT,
    SERIES_RANGE_PCT,
    UNSTABLE_CV_PCT,
)


@dataclass(frozen=True)
class Summary:
    n: int
    median: float
    mean: float
    stdev: float  # sample standard deviation; 0 when n == 1
    cv_pct: float | None  # None when the mean is 0 or n == 1
    ci_low: float | None  # repeats: CI of the median; None for series or a single sample
    ci_high: float | None
    ci_coverage: (
        float | None
    )  # actual coverage of [ci_low, ci_high] (order statistics are discrete)
    min: float
    max: float
    p05: float
    p95: float
    series: bool = False

    @property
    def unstable(self) -> bool:
        return not self.series and self.cv_pct is not None and self.cv_pct > UNSTABLE_CV_PCT


def median_ci(
    sorted_values: Sequence[float], level: float = CI_LEVEL
) -> tuple[float, float, float]:
    """Distribution-free CI of the median from order statistics: the widest symmetric pair
    (x_(k), x_(n+1-k)) whose coverage is at least `level`, else (min, max) with its coverage.

    Coverage of (x_(k), x_(n+1-k)) = 1 - 2 * P(Binomial(n, 1/2) <= k - 1)."""
    n = len(sorted_values)
    if n < 2:
        raise ValueError("a confidence interval needs at least 2 samples")

    def tail(k: int) -> float:  # P(B <= k - 1)
        return float(sum(math.comb(n, i) for i in range(k))) / float(1 << n)

    best_k = 1
    for k in range(1, n // 2 + 1):
        if 1 - 2 * tail(k) >= level:
            best_k = k
        else:
            break
    coverage = 1 - 2 * tail(best_k)
    return sorted_values[best_k - 1], sorted_values[n - best_k], coverage


def summarize(samples: Sequence[float], *, series: bool = False) -> Summary:
    values = [float(v) for v in samples]
    if not values:
        raise ValueError("cannot summarize an empty sample")
    if any(math.isnan(v) or math.isinf(v) for v in values):
        raise ValueError(f"non-finite sample in {values}")
    ordered = sorted(values)
    n = len(values)
    mean = statistics.fmean(values)
    median = statistics.median(values)
    low_pct, high_pct = SERIES_RANGE_PCT
    p05, p95 = percentile(ordered, low_pct), percentile(ordered, high_pct)
    if n == 1:
        return Summary(
            1, median, mean, 0.0, None, None, None, None, values[0], values[0], p05, p95, series
        )
    stdev = statistics.stdev(values)
    cv = (stdev / abs(mean) * 100.0) if mean != 0 else None
    if series:
        return Summary(
            n, median, mean, stdev, cv, None, None, None, ordered[0], ordered[-1], p05, p95, True
        )
    low, high, coverage = median_ci(ordered)
    return Summary(
        n, median, mean, stdev, cv, low, high, coverage, ordered[0], ordered[-1], p05, p95, False
    )


def percentile(sorted_values: Sequence[float], pct: float) -> float:
    """Linear-interpolated percentile of already sorted values (same as numpy 'linear')."""
    if not sorted_values:
        raise ValueError("percentile of an empty sequence")
    if not 0.0 <= pct <= 100.0:
        raise ValueError(f"percentile out of range: {pct}")
    pos = pct / 100.0 * (len(sorted_values) - 1)
    lo = math.floor(pos)
    hi = math.ceil(pos)
    if lo == hi:
        return float(sorted_values[lo])
    return float(sorted_values[lo] + (sorted_values[hi] - sorted_values[lo]) * (pos - lo))


@dataclass(frozen=True)
class Difference:
    delta_pct: float  # (b - a) / a * 100, on the medians
    significant: bool
    method: str


def compare(a: Summary, b: Summary) -> Difference:
    """Is b really different from a? Size on the medians. A change counts when it is beyond the
    noise floor and, for repeats on both sides, the medians' confidence intervals do not overlap
    (conservative and distribution-free). Series and single samples: noise floor only."""
    if a.median == b.median:
        return Difference(0.0, False, "same value")
    # From zero there is no percentage, but a change from zero is still a change.
    delta = (b.median - a.median) / abs(a.median) * 100.0 if a.median else math.nan
    if abs(delta) < NOISE_FLOOR_PCT:  # never true for NaN
        return Difference(delta, False, f"below noise floor ({NOISE_FLOOR_PCT}%)")
    if a.series or b.series:
        return Difference(delta, True, "series: noise floor only")
    if a.ci_low is None or b.ci_low is None or a.ci_high is None or b.ci_high is None:
        return Difference(delta, True, "single samples: noise floor only")
    overlap = a.ci_low <= b.ci_high and b.ci_low <= a.ci_high
    return Difference(delta, not overlap, "median CIs overlap" if overlap else "median CIs apart")


def geomean(values: Sequence[float]) -> float:
    if not values or any(v <= 0 for v in values):
        raise ValueError("geometric mean needs positive values")
    return math.exp(statistics.fmean(math.log(v) for v in values))
