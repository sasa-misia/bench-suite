"""Priority and power saving of the tests' programs: asked process by process, then read back."""

from __future__ import annotations

import multiprocessing
import os
import subprocess
import sys
import time
from dataclasses import replace

import pytest

from benchsuite.core import proc, scheduling
from benchsuite.core.model import BenchResult, Status
from benchsuite.core.registry import load
from benchsuite.core.scheduling import Given, PowerSaving, Priority
from benchsuite.parameters.core import HIGH_PRIORITY_TESTS, WINDOWS_PRIORITY_CLASSES
from benchsuite.report.render import condition_notes, scheduling_line

windows = pytest.mark.skipif(sys.platform != "win32", reason="Windows processes")
SLEEP = [sys.executable, "-c", "import time; time.sleep(0.3)"]


def test_only_tests_that_exist_ask_for_high_priority_and_say_why() -> None:
    ids = {b.id for b in load().benchmarks}
    assert set(HIGH_PRIORITY_TESTS) <= ids and all(HIGH_PRIORITY_TESTS.values())
    # One more here must also pass `scheduling.needed(id)` to the program it runs.
    assert set(HIGH_PRIORITY_TESTS) == {"memory.latency"}
    assert scheduling.needed("memory.latency") is Priority.HIGH
    assert scheduling.needed("cpu.7zip") is Priority.NORMAL
    assert "realtime" not in {p.value for p in Priority}


def test_what_windows_answers_is_read_as_it_is() -> None:
    assert scheduling.power_saving(1, 0) == "off"
    assert scheduling.power_saving(1, 1) == "on"
    assert scheduling.power_saving(0, 0) == "system"
    assert scheduling.priority_name(WINDOWS_PRIORITY_CLASSES["high"]) == "high"
    assert scheduling.priority_name(0) is None and scheduling.priority_name(3) == "0x3"


@windows
def test_a_program_gets_what_was_asked() -> None:
    with scheduling.recorded() as given:
        proc.run(SLEEP, priority=Priority.HIGH)
        proc.run(SLEEP)
        proc.run(SLEEP)
    name = os.path.basename(sys.executable)
    assert given == [
        Given("bench-suite", "normal", given[0].priority, "off"),
        Given(name, "high", "high", "off"),
        Given(name, "normal", "normal", "off"),
    ]


@windows
def test_a_program_of_a_slowed_down_parent_still_runs_at_normal_priority() -> None:
    below = WINDOWS_PRIORITY_CLASSES["below normal"]
    code = (
        "import sys; from benchsuite.core import proc, scheduling\n"
        "with scheduling.recorded() as g: proc.run([sys.executable, '-c', 'import time; time.sleep(.3)'])\n"
        "print([x.priority for x in g])"
    )
    done = subprocess.run(
        [sys.executable, "-c", code],
        creationflags=below,
        capture_output=True,
        text=True,
        check=True,
    )
    assert done.stdout.strip() == "['below normal', 'normal']"


def test_a_process_that_is_gone_is_not_said_to_be_fine() -> None:
    with scheduling.recorded() as given:
        scheduling.adopt(2**22 + 1, "gone")
    assert given[-1] == Given(
        "gone", "normal", None, "unknown" if sys.platform == "win32" else None
    )


@windows
def test_an_ended_program_does_not_look_slowed_down() -> None:
    with subprocess.Popen([sys.executable, "-c", ""]) as ended, scheduling.recorded() as given:
        ended.wait()
        scheduling.adopt(ended.pid, "ended")
    assert given[-1].power_saving == "unknown"


def test_the_workers_of_a_test_are_recorded() -> None:
    worker = multiprocessing.get_context("spawn").Process(target=time.sleep, args=(20,))
    worker.start()
    try:
        with scheduling.recorded() as given:
            scheduling.adopt_workers("python")
    finally:
        worker.terminate()
        worker.join()
    saving = "off" if sys.platform == "win32" else None
    assert [g for g in given if g.program == "python"] == [
        Given("python", "normal", given[-1].priority, saving)
    ]
    assert given[-1].priority is not None


def test_what_a_program_says_of_itself_replaces_what_was_seen() -> None:
    with scheduling.recorded() as given:
        scheduling.record(Given("memprobe", "normal", "nice -10", None))
        scheduling.correct(Given("memprobe", "high", "high", None))
    assert [g for g in given if g.program == "memprobe"] == [
        Given("memprobe", "high", "high", None)
    ]


def _result(*given: Given) -> BenchResult:
    conditions = {"scheduling": scheduling.as_dicts(list(given))}
    return BenchResult("a.b", "a", Status.OK, "", (), {}, (), "", 1.0, conditions)


def test_the_report_says_it_in_words() -> None:
    fine = _result(Given("7zr.exe", "normal", "normal", "off"))
    assert condition_notes(fine) == [] and "normal priority" in scheduling_line(fine)
    high = _result(
        Given("bench-suite", "normal", "normal", "off"),
        Given("MemProbe.exe", "high", "high", "off"),
    )
    assert condition_notes(high) == [] and "MemProbe.exe" in scheduling_line(high)
    refused = _result(Given("memprobe", "high", "normal", None))
    assert "memprobe" in condition_notes(refused)[0] and "power" not in scheduling_line(refused)
    slowed = _result(Given("7zr.exe", "normal", "normal", PowerSaving.SYSTEM.value))
    assert "7zr.exe" in condition_notes(slowed)[0]


def test_the_report_does_not_claim_what_it_does_not_know() -> None:
    fine = Given("bench-suite", "normal", "normal", "off")
    audio = replace(_result(fine), info={"workload": {"rt_priority": True}})
    assert "real time" in scheduling_line(audio) and "like the programs" not in scheduling_line(
        audio
    )
    admin = _result(fine, Given("DpcProbe.exe", "normal", None, "unknown"))
    assert scheduling_line(admin).startswith("Not known") and "DpcProbe.exe" in scheduling_line(
        admin
    )
    assert scheduling_line(replace(_result(fine), status=Status.FAILED)) == ""


def test_older_runs_and_damaged_ones_say_nothing() -> None:
    for conditions in ({}, {"scheduling": None}, {"scheduling": [3]}):
        old = BenchResult("a.b", "a", Status.OK, "", (), {}, (), "", 1.0, conditions)
        assert condition_notes(old) == [] and scheduling_line(old) == ""
