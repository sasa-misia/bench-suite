"""The app's side door: JSON lines during a run, answers and stop on the standard input, and the
data of the choices and of the saved runs."""

from __future__ import annotations

import dataclasses
import json
import queue
import subprocess
import sys
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import psutil
import pytest

from benchsuite import app_data, cli, cli_output
from benchsuite.core import platform, preflight, registry
from benchsuite.core.model import Benchmark, BenchResult, Status
from benchsuite.core.paths import BenchPaths
from benchsuite.core.runner import Runner


class App:
    """The other end of the pipe: lines the app writes, one at a time."""

    def __init__(self) -> None:
        self.lines: queue.Queue[str | None] = queue.Queue()

    def __iter__(self) -> Iterator[str]:
        while (line := self.lines.get()) is not None:
            yield line


@pytest.fixture
def stops(monkeypatch: pytest.MonkeyPatch) -> queue.Queue[bool]:
    calls: queue.Queue[bool] = queue.Queue()
    monkeypatch.setattr(cli_output, "interrupt", lambda: calls.put(True))
    return calls


def _events(text: str) -> list[dict[str, object]]:
    return [json.loads(line) for line in text.splitlines()]


def test_questions_are_answered_by_the_app(
    stops: queue.Queue[bool], capsys: pytest.CaptureFixture[str]
) -> None:
    app = App()
    out = cli_output.JsonLines(app)
    app.lines.put("yes\n")
    assert out.confirm("Download 2 GB? “naïve” café") is True
    app.lines.put("no\n")
    assert out.confirm("again?") is False
    assert _events(capsys.readouterr().out)[0] == {
        "event": "ask",
        "text": "Download 2 GB? “naïve” café",
    }
    assert stops.empty()
    app.lines.put(None)


@pytest.mark.parametrize("last", ["stop\n", None])  # the button, and the app closed or crashed
def test_stop_and_a_closed_app_end_the_run(stops: queue.Queue[bool], last: str | None) -> None:
    app = App()
    out = cli_output.JsonLines(app)
    app.lines.put(last)
    assert stops.get(timeout=5) is True
    assert out.confirm("a question nobody will answer") is False


def test_a_run_tells_its_progress(
    tmp_path: Path,
    stops: queue.Queue[bool],
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    monkeypatch.setenv("BENCH_HOME", str(tmp_path))
    monkeypatch.setattr("sys.stdin", App())
    monkeypatch.setattr("benchsuite.core.conditions.wait_quiet", lambda _s: (1.0, 0.0))

    def measured(_self: Runner, bench: Benchmark, _dir: Path, cond: dict[str, Any]) -> BenchResult:
        return BenchResult(bench.id, bench.domain, Status.OK, "", (), {}, (), "", 1.0, cond)

    monkeypatch.setattr(Runner, "_measure", measured)  # the protocol, not the PC
    args = ["run", "--level", "quick", "--only", "system.inventory", "--force", "--events"]
    assert cli.main([*args, "--exclude", "x"]) == 2  # an unknown name: said, then the end
    assert _events(capsys.readouterr().out)[-1] == {"event": "end", "code": 2}
    assert cli.main(args) == 0
    events = _events(capsys.readouterr().out)
    kinds = [e["event"] for e in events if e["event"] != "say"]
    assert kinds == ["plan", "test_start", "test_done", "report", "end"]
    done = next(e for e in events if e["event"] == "test_done")
    assert (done["id"], done["status"]) == ("system.inventory", "ok")
    report = next(e for e in events if e["event"] == "report")
    assert Path(str(report["report"])).is_file()
    saved = app_data.runs(BenchPaths(tmp_path))["runs"]
    assert [(r["ok"], r["total"], r["complete"]) for r in saved] == [(1, 1, True)]


SLEEPER = """
import subprocess, sys
from benchsuite.cli_output import JsonLines
out = JsonLines(sys.stdin)
child = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(60)"])
try:
    out.event("started")  # the stop may come before this returns
    child.wait()
    out.event("not stopped")
except KeyboardInterrupt:
    child.wait(timeout=10)  # raises when the stop did not reach it
    out.event("stopped")
"""


@pytest.mark.parametrize("ending", ["stop\n", ""])
def test_a_real_stop_reaches_the_engine_and_what_it_started(ending: str) -> None:
    """The whole way, as the app does it: hidden console on Windows, own group elsewhere."""
    flags = subprocess.CREATE_NO_WINDOW if sys.platform == "win32" else 0
    engine = subprocess.Popen(
        [sys.executable, "-c", SLEEPER],
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        text=True,
        creationflags=flags,
        start_new_session=sys.platform != "win32",
    )
    assert engine.stdin is not None and engine.stdout is not None
    assert json.loads(engine.stdout.readline())["event"] == "started"
    engine.stdin.write(ending)
    engine.stdin.close()  # with no word before: the app crashed
    assert json.loads(engine.stdout.readline()) == {"event": "stopped"}
    engine.stdout.close()
    engine.wait(timeout=10)


TOOL_USER = """
import sys
from benchsuite.cli_output import JsonLines
from benchsuite.core import proc
out = JsonLines(sys.stdin)
out.event("tool", said=proc.run([sys.executable, "-c", "print(1)"], timeout_s=20).stdout.strip())
"""


def test_programs_start_while_the_app_can_still_write() -> None:
    """The engine reads the app's pipe all the time: a tool that inherits it hangs on Windows."""
    engine = subprocess.Popen(
        [sys.executable, "-c", TOOL_USER],
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        text=True,
        start_new_session=sys.platform != "win32",
        creationflags=subprocess.CREATE_NO_WINDOW if sys.platform == "win32" else 0,
    )
    assert engine.stdout is not None
    said = engine.stdout.readline()
    engine.communicate(timeout=30)
    assert json.loads(said) == {"event": "tool", "said": "1"}


def test_a_stop_goes_past_a_program_it_cannot_open(monkeypatch: pytest.MonkeyPatch) -> None:
    closed: list[int] = []

    class Child:
        def __init__(self, pid: int) -> None:
            self.pid = pid

        def wait(self, _timeout: float) -> None:
            if self.pid == 1:
                raise psutil.AccessDenied(self.pid)  # one that runs as administrator
            raise psutil.TimeoutExpired(0)

        def terminate(self) -> None:
            closed.append(self.pid)

    monkeypatch.setattr(
        psutil.Process,
        "children",
        lambda _self, recursive: [Child(1), Child(2)] if recursive else [],
    )
    monkeypatch.setattr(cli_output.os, "kill", lambda *_a: None)
    monkeypatch.setattr(cli_output.os, "killpg", lambda *_a: None, raising=False)
    cli_output.interrupt()
    assert closed == [2]


def test_catalog_has_every_test_with_its_levels(tmp_path: Path) -> None:
    reg = registry.load()
    data = json.loads(json.dumps(app_data.catalog(reg, platform.current(), BenchPaths(tmp_path))))
    assert data["lang_saved"] == "auto"  # nothing chosen: the language of the system
    tests = {t["id"]: t for m in data["modules"] for t in m["tests"]}
    assert set(tests) == {b.id for b in reg.benchmarks} - {"system.inventory"}
    for bench in reg.benchmarks:
        if bench.id in tests:
            assert bench.min_level.value in tests[bench.id]["levels"]
    assert data["downloads"] and all(mb > 0 for mb in data["downloads"].values())
    assert "deep" in tests["cpu.sustained"]["levels"]
    assert "quick" not in tests["cpu.sustained"]["levels"]


def test_a_no_before_the_start_has_its_own_exit_code(monkeypatch: pytest.MonkeyPatch) -> None:
    """docs/app-protocol.md: 3 is "nothing was run", for the app not a failure."""
    busy = dataclasses.replace(preflight.check(), level="critical")
    monkeypatch.setattr(preflight, "check", lambda: busy)
    monkeypatch.setattr(cli_output.Terminal, "confirm", lambda _self, _question: False)
    monkeypatch.setattr(cli, "temporary_space", lambda *_a: pytest.fail("something was run"))
    assert cli.main(["run", "--level", "quick", "--only", "system.settings", "--lang", "en"]) == 3
