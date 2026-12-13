import math

import pytest

from benchsuite.core.stats import compare, geomean, median_ci, percentile, summarize


def test_summarize_hand_computed() -> None:
    s = summarize([10.0, 12.0, 14.0])
    assert s.n == 3
    assert s.median == 12.0
    assert s.mean == 12.0
    assert s.stdev == pytest.approx(2.0)
    assert s.cv_pct == pytest.approx(100 * 2 / 12)
    # n=3: no pair reaches 95%, so (min, max) with coverage 1 - 2 * (1/8) = 75%.
    assert (s.ci_low, s.ci_high) == (10.0, 14.0)
    assert s.ci_coverage == pytest.approx(0.75)


def test_median_ci_order_statistics() -> None:
    # n=10: (x(2), x(9)) has coverage 1 - 2 * P(B<=1) = 1 - 2 * 11/1024 = 97.85% >= 95%,
    # (x(3), x(8)) only 1 - 2 * 56/1024 = 89.06%: the interval is (x(2), x(9)).
    values = [float(v) for v in range(1, 11)]
    low, high, coverage = median_ci(values)
    assert (low, high) == (2.0, 9.0)
    assert coverage == pytest.approx(1 - 2 * 11 / 1024)
    with pytest.raises(ValueError):
        median_ci([1.0])


def test_single_sample_has_no_interval() -> None:
    s = summarize([5.0])
    assert s.n == 1 and s.ci_low is None and s.cv_pct is None and not s.unstable


def test_series_claim_no_interval_and_are_never_unstable() -> None:
    s = summarize([1.0, 50.0, 2.0, 80.0, 3.0], series=True)
    assert s.series and s.ci_low is None and not s.unstable
    assert s.p05 <= s.median <= s.p95


def test_rejects_empty_and_non_finite() -> None:
    with pytest.raises(ValueError):
        summarize([])
    with pytest.raises(ValueError):
        summarize([1.0, math.nan])


def test_percentile_matches_linear_interpolation() -> None:
    values = [1.0, 2.0, 3.0, 4.0]
    assert percentile(values, 0) == 1.0
    assert percentile(values, 100) == 4.0
    assert percentile(values, 50) == pytest.approx(2.5)
    assert percentile(values, 99) == pytest.approx(3.97)


def test_compare_noise_floor_and_intervals() -> None:
    a = summarize([100.0, 101.0, 99.0, 100.5, 99.5])
    small = summarize([101.0, 102.0, 100.0, 101.5, 100.5])
    assert not compare(a, small).significant  # ~1% < noise floor
    big = summarize([120.0, 121.0, 119.0, 120.5, 119.5])
    diff = compare(a, big)
    assert diff.significant and diff.delta_pct == pytest.approx(20.0)
    overlapping = summarize([90.0, 160.0, 120.0, 125.0, 95.0])  # +20% median, wide spread
    assert not compare(a, overlapping).significant


def test_compare_from_zero_is_a_change_without_a_percentage() -> None:
    zero, some = summarize([0.0] * 5), summarize([10.0, 11.0, 12.0, 11.0, 10.0])
    diff = compare(zero, some)
    assert math.isnan(diff.delta_pct) and diff.significant
    assert not compare(zero, zero).significant and compare(some, zero).significant


def test_compare_series_uses_noise_floor_only() -> None:
    a = summarize([10.0, 30.0, 20.0], series=True)
    b = summarize([12.0, 32.0, 22.0], series=True)
    diff = compare(a, b)
    assert diff.significant and "series" in diff.method


def test_geomean() -> None:
    assert geomean([2.0, 8.0]) == pytest.approx(4.0)
    with pytest.raises(ValueError):
        geomean([1.0, 0.0])
