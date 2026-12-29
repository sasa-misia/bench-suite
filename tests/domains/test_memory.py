"""Tests of the memory domain: STREAM kernels and byte counting, MemProbe parsing and levels."""

from __future__ import annotations

import json
import statistics
import sys
from dataclasses import replace
from pathlib import Path

import numpy as np
import pytest

from benchsuite.core import native, scheduling
from benchsuite.core.model import Level
from benchsuite.core.registry import load
from benchsuite.domains.memory import bandwidth, latency
from benchsuite.domains.memory.latency_analysis import (
    KB,
    Point,
    ProbeFormatError,
    parse,
    pick_levels,
)
from benchsuite.domains.memory.stream import (
    KERNELS,
    Arrays,
    Team,
    pass_seconds,
    run_kernel,
    slices,
)
from benchsuite.parameters.memory import LATENCY_CACHE_FIT_PCT, LATENCY_MIDPOINT_FROM_LEVEL
from tests.helpers import make_context

SAMPLE = Path(__file__).parent / "samples" / "memprobe_i7-1260p.json"


def test_slices_cover_everything_once() -> None:
    parts = slices(10, 3)
    assert parts == [(0, 3), (3, 6), (6, 10)]
    with pytest.raises(ValueError):
        slices(2, 3)


def test_stream_byte_counting() -> None:
    assert bandwidth.stream_bytes("copy", 1000) == 16_000
    assert bandwidth.stream_bytes("triad", 1000) == 24_000


@pytest.mark.parametrize("threads", [1, 3])
def test_stream_kernels_compute_stream_values(threads: int) -> None:
    arrays = Arrays(10_007, 3.0, 64)  # odd size and small block: uneven slices
    try:
        team = Team(arrays, threads, 60.0)
        try:
            for kernel in KERNELS:  # each kernel repeated, in STREAM order, as the benchmark
                for _ in range(2):
                    assert team.time(kernel) > 0
        finally:
            team.close()
        arrays.check()
        assert arrays.a[-1] == 3.0 + 3.0 * 4.0
    finally:
        arrays.close()


def test_pass_seconds_spans_earliest_start_to_latest_end() -> None:
    assert pass_seconds([10.0, 12.0, 10.5, 13.0], (9.0, 14.0)) == pytest.approx(3.0)
    with pytest.raises(RuntimeError):  # a stamp from an earlier pass: outside this pass
        pass_seconds([5.0, 12.0, 10.5, 13.0], (9.0, 14.0))
    with pytest.raises(RuntimeError):
        pass_seconds([10.0, 12.0, 11.0], (9.0, 14.0))


def test_stream_check_detects_skipped_slice() -> None:
    arrays = Arrays(100, 3.0, 16)
    try:
        views = (arrays.a, arrays.b, arrays.c)
        for kernel in KERNELS:
            run_kernel(kernel, views, 3.0, np.empty(16), 0, 50)  # second half never computed
        del views
        with pytest.raises(RuntimeError):
            arrays.check()
    finally:
        arrays.close()


def test_parse_recorded_probe_output() -> None:
    result = parse(json.loads(SAMPLE.read_text(encoding="utf-8")))
    assert result.cache_bytes == {1: 48 * KB, 2: 1280 * KB, 3: 18432 * KB}
    assert result.ladder[0].bytes == 16 * KB
    assert len(result.ladder[0].ns) == 3
    assert result.threads_nt == 16
    assert result.cpu["pinned"] is True
    assert (result.version, result.node_bytes, result.read_buffer_mb) == (2, 64, 256)


def test_parse_rejects_other_documents() -> None:
    with pytest.raises(ProbeFormatError):
        parse({"probe": "Other"})
    with pytest.raises(ProbeFormatError):
        parse({"probe": "MemProbe", "ladder": []})


FIT = {1: 50.0, 2: 50.0, 3: 25.0}


def test_pick_levels_uses_a_share_of_each_cache() -> None:
    ladder = [
        Point(kb * KB, (float(i),))
        for i, kb in enumerate([16, 24, 32, 512, 640, 2048, 4096, 8192, 262144])
    ]
    caches = {1: 48 * KB, 2: 1280 * KB, 3: 18432 * KB}
    picked = pick_levels(ladder, caches, FIT, 8, 3)
    # L3: bound sqrt(1280 KB x 25% of 18432 KB) = 2428 KB, not 4608 KB: 2048, not 4096
    assert {k: v.bytes // KB for k, v in picked.items()} == {
        "l1": 24,
        "l2": 640,
        "l3": 2048,
        "dram": 262144,
    }
    no_midpoint = pick_levels(ladder, caches, FIT, 8, 4)
    assert no_midpoint["l3"].bytes == 4096 * KB


def test_pick_levels_skips_what_the_ladder_cannot_show() -> None:
    ladder = [Point(16 * KB, (1.0,)), Point(64 * KB * KB, (90.0,))]
    picked = pick_levels(ladder, {1: 48 * KB, 2: 2048 * KB, 3: 36 * KB * KB}, FIT, 8, 3)
    assert set(picked) == {"l1"}  # no L2/L3 point, 64 MB < 8 x 36 MB


def test_l3_point_of_recorded_ladder_is_on_the_plateau() -> None:
    """On the recorded i7-1260P ladder the L3 plateau is ~26 ns at 2-4 MB and the cliff starts
    at 5.8 MB (77 ns); the configured rule must land on the plateau, not near the cliff."""
    result = parse(json.loads(SAMPLE.read_text(encoding="utf-8")))
    picked = pick_levels(
        result.ladder, result.cache_bytes, LATENCY_CACHE_FIT_PCT, 8, LATENCY_MIDPOINT_FROM_LEVEL
    )
    l3 = picked["l3"]
    assert l3.bytes == 2048 * KB
    assert 20 < statistics.median(l3.ns) < 30


def test_metrics_from_recorded_output() -> None:
    result = parse(json.loads(SAMPLE.read_text(encoding="utf-8")))
    keys = {m.key for m in latency.metrics_for(result)}
    assert {"l1_ns", "l2_ns", "l3_ns", "read_1t", "read_nt"} <= keys


def test_domain_registered() -> None:
    reg = load()
    assert [b.id for b in reg.benchmarks if b.domain == "memory"] == [
        "memory.bandwidth",
        "memory.latency",
    ]
    assert reg.domain("memory").order == 20


@pytest.mark.parametrize(("given", "said"), [("high", 0), ("normal", 1), ("nice 5", 1)])
def test_a_latency_at_high_priority_is_not_compared_with_an_older_one(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, given: str, said: int
) -> None:
    doc = json.loads(SAMPLE.read_text(encoding="utf-8"))
    doc["priority"] = {"given": given, "error": "" if given == "high" else "Permission denied"}
    asked: list[str] = []

    def probe(_exe: Path, args: list[str], **_: object) -> object:
        asked.extend(args)
        return doc

    monkeypatch.setattr(latency, "_probe", lambda _ctx: tmp_path / "memprobe")
    monkeypatch.setattr(native, "run_json", probe)
    ctx = make_context(tmp_path, Level.QUICK)
    told: list[object] = []
    ctx = replace(ctx, platform=replace(ctx.platform, os="linux"), progress=told.append)
    with scheduling.recorded() as seen:
        out = latency.run(ctx)
    assert "--nice" in asked and len(told) == 1 + said
    assert (seen[-1].asked, seen[-1].priority) == ("high", given)
    assert out.info["metric_workload"]["dram_ns"].get("priority") == ("high" if not said else None)
    assert "read_1t" not in out.info["metric_workload"]  # measured at normal priority, as before


@pytest.mark.hardware
@pytest.mark.skipif(sys.platform != "win32", reason="MemProbe is Windows-only")
def test_latency_probe_runs_here(tmp_path: Path) -> None:
    out = latency.run(make_context(tmp_path, Level.QUICK))
    assert {"l1_ns", "dram_ns"} <= {m.key for m in out.metrics}
