"""What makes two runs comparable: conditions, coverage of the scores, state of the PC, and the
names of the run folders."""

from __future__ import annotations

import dataclasses
from datetime import datetime
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from benchsuite.cli_output import Terminal
from benchsuite.core import conditions, control, i18n, registry, results
from benchsuite.core.context import Options
from benchsuite.core.model import BenchResult, Better, Level, Metric, Status
from benchsuite.core.paths import BenchPaths
from benchsuite.core.platform import PlatformInfo
from benchsuite.core.results import RunMeta, RunRecord
from benchsuite.core.runner import plan
from benchsuite.report import compare, state
from benchsuite.report.dashboard import why_not_scored
from benchsuite.report.score import common_scores, deltas, scores

REG = registry.load()
WHEN = datetime(2026, 12, 22, 10, 30, 5)

RAN = {
    "scheduling": [
        {"program": "7zr.exe", "asked": "normal", "priority": "normal", "power_saving": "off"}
    ]
}
RAN_BELOW = {"scheduling": [{**RAN["scheduling"][0], "priority": "below normal"}]}


def _metric(key: str, value: float, better: Better = Better.HIGHER) -> Metric:
    return Metric.of(key, key, "MB/s", better, [value] * 3)


def _bench(bench: str, *metrics: Metric, **cond: Any) -> BenchResult:
    return BenchResult(
        bench, bench.split(".", maxsplit=1)[0], Status.OK, "", metrics, {}, (), "", 1.0, cond
    )


def _run(host: str, *items: BenchResult) -> RunRecord:
    meta = RunMeta(
        schema="2.0", tool_version="0", run_id=host, label="", level="quick", host=host,
        started_at="2026-01-01T10:00:00+01:00", finished_at="", platform={"machine_id": host},
        options={}, selection=(), complete=True,
    )  # fmt: skip
    return RunRecord(meta, items, Path(host))


@pytest.mark.parametrize(
    ("ref", "cand", "reason"),
    [
        ({"on_battery": False}, {"on_battery": True}, "compare.on_battery"),
        ({"on_battery": None}, {"on_battery": True}, "compare.on_battery"),  # a desktop
        ({"on_battery": True}, {"on_battery": True}, None),
        ({"on_battery": True}, {"on_battery": True, **RAN}, "compare.power_saving_on_battery"),
        ({"on_battery": True, **RAN}, {"on_battery": True, **RAN}, None),
        ({}, RAN, None),  # on mains power
        (RAN, RAN_BELOW, "compare.other_priority"),
        ({"background_cpu_pct": 1.0}, {"background_cpu_pct": 25.0}, "compare.too_busy"),
        ({"background_cpu_pct": 1.0}, {"background_cpu_pct": 15.0}, None),  # only a warning
    ],
)
def test_conditions_decide_what_is_compared(
    ref: dict[str, Any], cand: dict[str, Any], reason: str | None
) -> None:
    a = _run("a", _bench("cpu.7zip", _metric("m", 1), **ref))
    b = _run("b", _bench("cpu.7zip", _metric("m", 2), **cand))
    for pair in ((a, b), (b, a)):
        items, skipped = deltas(*pair, REG)
        assert bool(items) is (reason is None)
        assert [getattr(s.reason, "key", "") for s in skipped] == ([reason] if reason else [])


def test_the_state_of_the_pc_is_compared_also_when_busy() -> None:
    a = _run("a", _bench("pcstate.processes", _metric("m", 1), background_cpu_pct=50.0))
    assert deltas(a, a, REG)[0]


def test_a_metric_that_became_neutral_does_not_score_older_runs() -> None:
    old = _run("a", _bench("cpu.sustained", _metric("drop", 2, Better.LOWER), _metric("s", 5)))
    new = _run("b", _bench("cpu.sustained", _metric("drop", 0.2, Better.INFO), _metric("s", 5)))
    assert scores(old, new, REG).overall == pytest.approx(100)
    assert scores(new, old, REG).overall == pytest.approx(100)
    older = _run("c", _bench("cpu.sustained", _metric("drop", 0.2, Better.LOWER), _metric("s", 5)))
    assert scores(old, older, REG).overall == pytest.approx(100)  # both from before
    items, _ = deltas(new, old, REG)
    assert {d.metric.key: d.verdict for d in items} == {"drop": "changed", "s": "same"}
    assert compare._top(items) == ([], [])


def test_scores_say_how_many_tests_they_cover() -> None:
    a = _run("a", _bench("cpu.7zip", _metric("m", 1)), _bench("storage.diskspd", _metric("m", 1)))
    b = _run(
        "b", _bench("cpu.7zip", _metric("m", 1)), _bench("storage.sequential", _metric("m", 1))
    )
    got = scores(a, b, REG)
    assert (got.tests, got.tests_total) == (1, 3)


def test_a_ranking_uses_the_same_tests_for_every_pc() -> None:
    cpu, disk = _bench("cpu.7zip", _metric("m", 1)), _bench("storage.small_files", _metric("m", 1))
    ref = _run("ref", cpu, disk)
    slow_disk = _run("a", cpu, _bench("storage.small_files", _metric("m", 0.25)))
    no_disk = _run("b", cpu)
    empty = _run("c", _bench("pcstate.processes", _metric("n", 1)))
    got = common_scores(ref, [ref, slow_disk, no_disk, empty], REG)
    # Overall on the CPU only, which all three have; the disk is still shown in its module.
    assert [s.overall for s in got] == [pytest.approx(100)] * 3 + [None]
    assert got[1].domains["storage"] == pytest.approx(25)


def test_coverage_counts_the_tests_behind_the_overall_score() -> None:
    cpu, disk = _bench("cpu.7zip", _metric("m", 1)), _bench("storage.diskspd", _metric("m", 1))
    ref = _run("ref", cpu, disk)
    got = common_scores(ref, [ref, _run("a", cpu)], REG)
    assert [s.tests for s in got] == [1, 1]


def test_nobody_to_answer_is_a_no(monkeypatch: pytest.MonkeyPatch) -> None:
    def closed(_prompt: str) -> str:
        raise EOFError

    monkeypatch.setattr("sys.stdin", SimpleNamespace(isatty=lambda: True))
    monkeypatch.setattr("builtins.input", closed)
    assert Terminal().confirm("sure?") is False


def test_no_shared_test_says_so() -> None:
    a, b = _bench("cpu.7zip", _metric("m", 1)), _bench("cpu.blas", _metric("m", 1))
    got = common_scores(_run("ref", a, b), [_run("ref", a, b), _run("a", a), _run("b", b)], REG)
    assert [s.overall for s in got] == [None] * 3
    assert got[0].not_shared == ("cpu.7zip", "cpu.blas")
    assert why_not_scored(got[1]).key == "dashboard.none_shared"


def test_a_metric_workload_drops_that_metric_only() -> None:
    def run(host: str, **gb: float) -> RunRecord:
        result = _bench("storage.sustained_write", *(_metric(k, 1) for k in gb))
        info = {"metric_workload": {k: {"planned_gb": v} for k, v in gb.items()}}
        return _run(host, dataclasses.replace(result, info={"workload": {}, **info}))

    items, skipped = deltas(run("a", c=24.0), run("b", c=23.9, d=4.0), REG)
    assert [d.metric.key for d in items] == ["c"] and not skipped  # one more drive, same test of c
    items, skipped = deltas(run("a", c=24.0, d=24.0), run("b", c=24.0, d=4.0), REG)
    assert [d.metric.key for d in items] == ["c"]
    assert [s.bench_id for s in skipped] == ["storage.sustained_write (d)"]


def test_a_change_from_zero_is_among_the_biggest() -> None:
    def run(host: str, misses: float, speed: float) -> RunRecord:
        return _run(
            host, _bench("audio.dsp_rt", _metric("miss", misses, Better.LOWER), _metric("s", speed))
        )

    worse, better = compare._top(deltas(run("a", 0, 10), run("b", 500, 5), REG)[0])
    assert [d.metric.key for d in worse] == ["miss", "s"] and not better


def test_metrics_measured_on_one_pc_only_are_listed() -> None:
    a = _run("a", _bench("cpu.7zip", _metric("m", 1), _metric("extra", 1)))
    b = _run("b", _bench("cpu.7zip", _metric("m", 1)))
    assert compare.gaps(a, b, ()) == [("cpu.7zip: 1 metrics", "measured only on a")]


def test_the_control_measure_tells_the_state_from_the_change() -> None:
    def run(host: str, ms: float, mode: str = "balanced") -> RunRecord:
        cond = {"control_1t_ms": 10.0, "control_nt_ms": ms, "power_mode": mode}
        return _run(host, *(_bench(f"cpu.t{i}", _metric("m", 1), **cond) for i in range(6)))

    assert state.shift_pct(run("a", 20), run("a", 25)) == pytest.approx(-20)
    few = dataclasses.replace(run("a", 25), results=run("a", 25).results[:3])
    assert state.shift_pct(run("a", 20), few) is None  # single readings are noise
    busy = [
        dataclasses.replace(r, conditions={**r.conditions, "background_cpu_pct": 60.0})
        for r in run("a", 25).results
    ]
    assert state.shift_pct(run("a", 20), _run("a", *busy)) is None  # load, not state
    assert state.shift_pct(run("a", 20), run("b", 25)) is None  # two PCs: says nothing
    assert state.shift_pct(run("a", 20), _run("a", _bench("cpu.7zip", _metric("m", 1)))) is None
    assert state.notes(run("a", 20), run("a", 21)) == []
    keys = [n.key for n in state.notes(run("a", 20), run("a", 25, "best_performance"))]
    assert keys == ["state.shift_slower", "state.power_mode_differs"]


def test_control_measure_runs() -> None:
    got = control.measure(2)
    assert set(got) == {"control_1t_ms", "control_nt_ms"} and all(v > 0 for v in got.values())


def test_run_folder_names(tmp_path: Path) -> None:
    paths = BenchPaths(tmp_path)

    def name(scope: str, label: str) -> str:
        return results.new_run_dir(paths, "pc", "quick", scope, label, WHEN).name

    assert name("full", "before") == "2026-12-22_10-30_quick_full_before"
    assert name("full", "quick") == "2026-12-22_10-30_quick_full"  # never quick twice
    assert name("audio", "Audio") == "2026-12-22_10-30_quick_audio"
    assert name("audio", "") == "2026-12-22_10-30_quick_audio_2"  # same minute, same name


def test_an_exact_run_name_wins_over_longer_ones(tmp_path: Path) -> None:
    paths = BenchPaths(tmp_path)
    for label in ("", "", "studio"):
        folder = results.new_run_dir(paths, "pc", "quick", "full", label, WHEN)
        (folder / results.RUN_FILE).write_text("{}", encoding="utf-8")
    assert results.resolve(paths, "2026-12-22_10-30_quick_full").name.endswith("_full")


def test_power_not_told_is_not_battery(monkeypatch: pytest.MonkeyPatch) -> None:
    for plugged, expected in ((None, None), (True, False), (False, True)):
        found = SimpleNamespace(power_plugged=plugged, percent=80)
        monkeypatch.setattr(conditions.psutil, "sensors_battery", lambda f=found: f, raising=False)
        assert conditions.on_battery() is expected


def test_run_scope() -> None:
    info = PlatformInfo("windows", "x86_64", False, 8, 4, "h", "3")

    def scope(**chosen: tuple[str, ...]) -> str:
        return i18n.render(plan(REG, Level.QUICK, info, Options(), **chosen).scope, "en")

    assert scope() == "full"
    assert scope(domains=("audio", "cpu")) == "audio-cpu"
    assert scope(domains=("audio", "cpu", "gpu")) == "3-modules"
    assert scope(only=("cpu.7zip",)) == "cpu.7zip"
    assert scope(only=("cpu.7zip", "cpu.blas")) == "2-tests"
    assert scope(exclude=("cpu.blas",)) == "partial"


def test_runs_are_listed_in_the_order_they_started(tmp_path: Path) -> None:
    paths = BenchPaths(tmp_path)
    for name in (
        "2026-12-22_10-31_quick_full",
        "2026-12-22_103000_quick",
        "2026-12-21_23-59_deep_x",
    ):
        folder = paths.results / "pc" / name
        folder.mkdir(parents=True)
        (folder / results.RUN_FILE).write_text("{}", encoding="utf-8")
    assert [p.name[:16] for p in results.list_runs(paths)] == [
        "2026-12-21_23-59", "2026-12-22_10300", "2026-12-22_10-31",
    ]  # fmt: skip


def test_a_game_never_counts_in_the_score() -> None:
    bench = next(b for b in REG.benchmarks if b.id == "gpu.frametimes")
    assert not bench.scored
    a = _run("a", _bench("gpu.frametimes", _metric("m", 1)))
    other = dataclasses.replace(a.results[0], info={"workload": {"application": "other.exe"}})
    a = _run("a", dataclasses.replace(a.results[0], info={"workload": {"application": "g.exe"}}))
    assert not deltas(a, _run("b", other), REG)[0]
