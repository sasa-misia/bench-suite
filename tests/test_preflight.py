"""Pre-flight check: a laptop on battery is said before the run, and its run is no reference."""

from __future__ import annotations

from pathlib import Path

from benchsuite import cli
from benchsuite.core import preflight, registry
from benchsuite.core.model import BenchResult, Better, Metric, Status
from benchsuite.core.paths import BenchPaths
from benchsuite.core.results import RunMeta, RunRecord
from benchsuite.report import peers


def test_battery_is_a_warning_with_its_advice() -> None:
    assert preflight.classify(16, 1) == "ok"
    assert preflight.classify(16, 1, on_battery=True) == "warning"
    assert preflight.classify(16, 1, on_battery=None) == "ok"  # desktop: no battery
    assert preflight.classify(1, 1, on_battery=True) == "critical"
    advice = preflight.advice_for([], "warning", on_battery=True)
    assert advice[0].key == "preflight.advice.battery"
    assert "preflight.advice.battery" not in {a.key for a in preflight.advice_for([], "warning")}


def _record(tmp_path: Path, on_battery: bool) -> RunRecord:
    metric = Metric.of("speed", "speed", "MB/s", Better.HIGHER, [1.0, 1.0, 1.0])
    conditions = {"on_battery": on_battery, "standby_s": 0.0}
    result = BenchResult(
        "cpu.compress", "cpu", Status.OK, "", (metric,), {}, (), "", 1.0, conditions
    )
    meta = RunMeta(
        schema="2.0", tool_version="0", run_id="r", label="", level="quick", host="pc",
        started_at="", finished_at="", platform={"os": "windows"}, options={}, selection=(),
        complete=True,
    )  # fmt: skip
    return RunRecord(meta, (result,), tmp_path / "results" / "pc" / "r")


def test_a_run_on_battery_does_not_become_the_reference(tmp_path: Path) -> None:
    paths = BenchPaths(tmp_path)
    cli.first_reference(_record(tmp_path, on_battery=True), paths, registry.load())
    assert peers.saved(paths, "quick") is None
    cli.first_reference(_record(tmp_path, on_battery=False), paths, registry.load())
    assert peers.saved(paths, "quick") == "pc/r"
