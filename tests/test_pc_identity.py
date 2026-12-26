"""Each PC keeps its own folder of results, and comparisons name every run apart."""

from __future__ import annotations

import dataclasses
from pathlib import Path

import pytest

from benchsuite.core import platform, registry, results
from benchsuite.core.model import BenchResult, Better, Level, Metric, Status
from benchsuite.core.paths import BenchPaths
from benchsuite.core.results import RunMeta, RunRecord
from benchsuite.domains.audio import dsp_rt
from benchsuite.domains.storage import targets
from benchsuite.parameters.audio import DSP_PROBE_TIMEOUT_S
from benchsuite.report import peers
from benchsuite.report.dashboard import run_names
from tests.helpers import make_context


def _record(
    paths: BenchPaths, folder: str, host: str, label: str = "", machine_id: str | None = None,
    run_id: str = "",
) -> RunRecord:  # fmt: skip
    meta = RunMeta(
        schema="2.0", tool_version="0", run_id=run_id or f"2026-01-01_0_quick_{label}",
        label=label, level="quick", host=host, started_at="", finished_at="",
        platform={"os": "windows", "machine_id": machine_id}, options={}, selection=(),
        complete=True,
    )  # fmt: skip
    return RunRecord(meta, (), paths.results / folder / meta.run_id)


def _saved(
    paths: BenchPaths, folder: str, host: str, run_id: str, item: BenchResult,
    machine_id: str | None = None,
) -> RunRecord:  # fmt: skip
    record = dataclasses.replace(
        _record(paths, folder, host, machine_id=machine_id, run_id=run_id), results=(item,)
    )
    record.path.mkdir(parents=True)
    results.save(record)
    return record


def test_the_machine_id_is_a_short_hash_or_missing(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(platform, "_raw_machine_id", lambda: "1234-abcd")
    found = platform.machine_id()
    assert found is not None and len(found) == 8 and "1234" not in found
    assert found == platform.machine_id()  # stable

    def unreadable() -> str:
        raise OSError("no access")

    monkeypatch.setattr(platform, "_raw_machine_id", unreadable)
    assert platform.machine_id() is None


def test_same_name_different_machines_get_different_folders() -> None:
    """Windows ignores case: "studio" and "Studio" were one folder for two installations."""
    one, two = results.pc_folder("Studio", "26400d8c"), results.pc_folder("studio", "1f2e3d4c")
    assert one.lower() != two.lower()
    assert results.pc_folder("Studio", None) == "Studio"


def test_the_pc_of_a_run_is_read_from_the_run(tmp_path: Path) -> None:
    """Windows put the runs of "studio" and "Studio" in one folder: the folder says nothing."""
    paths = BenchPaths(tmp_path)
    now = _record(paths, "Studio-26400d8c", "Studio", machine_id="26400d8c")
    mine_before = _record(paths, "Studio", "Studio")  # before 0.2.3: no id
    beelink_before = _record(paths, "Studio", "studio")  # same folder, other PC
    beelink_now = _record(paths, "studio-1f2e3d4c", "studio", machine_id="1f2e3d4c")
    other = _record(paths, "MINI-PC", "MINI-PC")
    key = peers.pc_key([now, mine_before, beelink_before, beelink_now, other])
    assert key(now) == key(mine_before) != key(beelink_before) == key(beelink_now)
    assert key(other) not in (key(now), key(beelink_now))


def test_other_pcs_once_each_whatever_their_folders(tmp_path: Path) -> None:
    paths = BenchPaths(tmp_path / ".bench")
    item = BenchResult(
        "cpu.compress", "cpu", Status.OK, "", (Metric.of("a", "a", "MB/s", Better.HIGHER, [1.0] * 3),),
        {}, (), "", 1.0, {},
    )  # fmt: skip
    ref = _saved(paths, "Studio-26400d8c", "Studio", "2026-01-03_0_quick", item, "26400d8c")
    _saved(paths, "Studio", "Studio", "2026-01-01_0_quick", item)  # this PC, before 0.2.3
    _saved(paths, "Studio", "studio", "2026-01-02_0_quick", item)  # the Beelink, same folder
    _saved(paths, "studio-1f2e3d4c", "studio", "2026-01-04_0_quick", item, "1f2e3d4c")
    peers.save(paths, "quick", ref)
    found = peers.find(ref, paths, registry.load())
    assert [o.meta.host for o in found.others] == ["studio"]


def test_runs_with_the_same_label_are_named_apart(tmp_path: Path) -> None:
    paths = BenchPaths(tmp_path)
    ref = _record(paths, "a", "Studio", "riferimento")
    beelink = _record(paths, "b", "MINI-PC", "before")
    xiaomi = _record(paths, "c", "LAPTOP-B", "before")
    names = run_names([ref, beelink, xiaomi])
    assert len(set(names)) == 3 and "MINI-PC" in names[1]
    assert run_names([ref, beelink]) == ["riferimento", "before"]
    later = dataclasses.replace(
        beelink, meta=dataclasses.replace(beelink.meta, run_id="2026-01-02_0_quick_before")
    )
    assert len(set(run_names([beelink, later]))) == 2  # same PC, same label


def test_the_audio_probe_has_time_for_its_deep_level(tmp_path: Path) -> None:
    quick = make_context(tmp_path / "q")
    deep = make_context(tmp_path / "d", Level.DEEP)
    assert dsp_rt.probe_timeout_s(quick) == DSP_PROBE_TIMEOUT_S
    assert dsp_rt.probe_timeout_s(deep) > dsp_rt.expected_seconds(deep) > DSP_PROBE_TIMEOUT_S


def test_no_space_says_the_margin(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    gb = 1024**3
    monkeypatch.setattr(targets, "space", lambda _t: targets.Space(total=342 * gb, free=27 * gb))
    target = targets.Target("C:", "", tmp_path, "C")
    with pytest.raises(targets.BenchSkipped) as exc:
        targets.require_space(target, gb // 20)
    text = exc.value.args[0]
    assert text.params["margin_gb"] > 0 and text.params["needed_gb"] > 0
