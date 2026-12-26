"""Administrator steps through the Windows prompt (core/elevate.py) in the benchmarks that use it."""

from __future__ import annotations

import json
import shutil
import subprocess
import sys
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any

import pytest

from benchsuite.core import elevate, proc, signatures
from benchsuite.core.context import Options
from benchsuite.core.i18n import render
from benchsuite.core.model import BenchSkipped, Level
from benchsuite.domains.gpu import frametimes
from benchsuite.domains.integrity import system_scan
from tests.helpers import make_context

SAMPLES = Path(__file__).parent / "domains" / "samples"


def _context(
    tmp_path: Path, level: Level, options: Options | None = None, os_name: str | None = None
) -> Any:
    ctx = make_context(tmp_path, level, options, is_admin=False, os_name=os_name)
    ctx.raw_dir.mkdir(parents=True, exist_ok=True)
    return ctx


def test_system_scan_asks_once_for_both_scans(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    calls: list[list[str]] = []

    def fake(_exe: Path, args: list[str], **kwargs: Any) -> dict[str, Any]:
        calls.append(args)
        assert kwargs["out_flag"] == "-Out" and kwargs["is_admin"] is False
        return {"state": "Healthy", "error": None, "sfc_exit": 0}

    monkeypatch.setattr(elevate, "run_json_as_admin", fake)
    cbs = tmp_path / "Logs" / "CBS"
    cbs.mkdir(parents=True)
    # sfc's lines are dated after the scan started
    when = (datetime.now() + timedelta(seconds=5)).strftime("%Y-%m-%d %H:%M:%S")
    (cbs / "CBS.log").write_text(f"{when}, Info  CSI  00000001 [SR] Verify complete\n", "utf-8")
    monkeypatch.setenv("SYSTEMROOT", str(tmp_path))
    standard = system_scan.run(_context(tmp_path, Level.STANDARD, os_name="windows"))
    deep = system_scan.run(_context(tmp_path, Level.DEEP, os_name="windows"))
    assert "-Sfc" not in calls[0] and "-Sfc" in calls[1]
    assert not standard.findings and not deep.findings


def test_frametimes_asks_only_when_this_user_may_not_trace(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    asked: list[Any] = []

    def fake(_exe: Path, args: list[str], **kwargs: Any) -> int:
        asked.append(kwargs["purpose"])
        csv = Path(args[args.index("--output_file") + 1])
        shutil.copy(SAMPLES / "presentmon_2.6.csv", csv)
        return 0

    monkeypatch.setattr(frametimes, "_running", lambda _name: True)
    monkeypatch.setattr(frametimes, "_may_trace", lambda _ctx: False)
    monkeypatch.setattr(elevate, "run_as_admin", fake)
    ctx = _context(tmp_path, Level.QUICK, Options(game_process="game"))
    monkeypatch.setattr(ctx.tools, "path", lambda _tool: tmp_path / "PresentMon.exe")
    out = frametimes.run(ctx)
    assert asked and "game_avg_fps" in {m.key for m in out.metrics}


@pytest.mark.parametrize(
    ("status", "signer", "expected"),
    [
        ("Valid", "Microsoft Windows", "Microsoft Windows"),
        ("NotSigned", None, "Unknown"),
        (None, None, "could not be read"),
    ],
)
def test_the_publisher_comes_from_the_program_signature(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    status: str | None,
    signer: str | None,
    expected: str,
) -> None:
    exe = tmp_path / "probe.exe"

    def fake(paths: list[str], *_: Any) -> tuple[dict[str, signatures.Signature], list[str]]:
        return {p.lower(): signatures.Signature(p, True, status, signer) for p in paths}, []

    monkeypatch.setattr(signatures, "read", fake)
    assert expected in render(elevate._publisher(exe, tmp_path), "en")


def _wrapper(monkeypatch: pytest.MonkeyPatch, *, started: bool, timeout: bool) -> None:
    """The PowerShell wrapper: Yes answered (`started`), then killed at its timeout or failed."""
    monkeypatch.setattr(elevate, "_publisher", lambda _exe, _f: "x")

    def fake_run(_args: list[str], **kwargs: Any) -> Any:
        if started:
            Path(kwargs["env"]["BENCH_ELEVATE_MARK"]).write_text("started", "utf-8")
        if timeout:
            raise elevate.proc.ProcessError("timeout") from subprocess.TimeoutExpired("ps", 1)
        raise elevate.proc.ProcessError("powershell exit 1: ConvertFrom-Json failed")

    monkeypatch.setattr(elevate.proc, "run", fake_run)


def _ask(tmp_path: Path, args: list[str] | None = None) -> int:
    return elevate.run_as_admin(
        tmp_path / "p.exe",
        args or ["--x"],
        is_admin=False,
        purpose="test",
        say=lambda _t: None,
        timeout_s=1,
        log_to=tmp_path / "p.log",
    )


def test_no_answer_skips_but_a_program_past_its_time_is_an_error(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _wrapper(monkeypatch, started=False, timeout=True)
    with pytest.raises(BenchSkipped):
        _ask(tmp_path)
    _wrapper(monkeypatch, started=True, timeout=True)
    with pytest.raises(elevate.proc.ProcessError, match="may still be running"):
        _ask(tmp_path)
    _wrapper(monkeypatch, started=False, timeout=False)
    with pytest.raises(elevate.proc.ProcessError, match="ConvertFrom-Json"):
        _ask(tmp_path)
    assert not (tmp_path / "p.log.started").exists()


def test_past_its_time_is_the_same_error_when_the_suite_is_administrator(tmp_path: Path) -> None:
    with pytest.raises(elevate.ElevatedTimeoutError):
        elevate.run_as_admin(
            Path(sys.executable),
            ["-c", "import time; time.sleep(30)"],
            is_admin=True,
            purpose="test",
            say=lambda _t: None,
            timeout_s=0.5,
            log_to=tmp_path / "p.log",
        )


@pytest.mark.parametrize("code", [1223, 5])
def test_a_prompt_not_granted_skips_and_another_error_fails(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, code: int
) -> None:
    """Windows reports No, and a prompt it closed by itself, with the same code: 1223."""
    monkeypatch.setattr(elevate, "_publisher", lambda _exe, _f: "x")
    line = json.dumps({"status": "error", "code": code, "error": "x"})
    done = subprocess.CompletedProcess([], 0, stdout=line, stderr="")
    monkeypatch.setattr(elevate.proc, "run", lambda _args, **_k: done)
    with pytest.raises(BenchSkipped if code == 1223 else elevate.proc.ProcessError):
        _ask(tmp_path)


@pytest.mark.skipif(sys.platform != "win32", reason="runs Windows PowerShell")
def test_the_real_script_reports_the_code_of_windows(tmp_path: Path) -> None:
    """A program that does not exist fails before any prompt, through the same exception as a
    prompt answered No: the script must find the Windows code inside it (2: file not found)."""
    env = {
        **proc.windows_powershell_env(),
        "BENCH_ELEVATE_EXE": str(tmp_path / "missing.exe"),
        "BENCH_ELEVATE_ARGS": '["--x", "a b"]',
        "BENCH_ELEVATE_MARK": str(tmp_path / "mark"),
    }
    command = ["powershell.exe", "-NoProfile", "-NonInteractive", "-Command", elevate.SCRIPT]
    status = json.loads(proc.run(command, timeout_s=60, env=env).stdout)
    assert status["status"] == "error" and status["code"] == 2
    assert not (tmp_path / "mark").exists()


def test_a_scan_past_its_time_is_skipped_with_the_reason(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def fake(*_: Any, **_k: Any) -> Any:
        raise elevate.ElevatedTimeoutError("powershell.exe may still be running")

    monkeypatch.setattr(elevate, "run_json_as_admin", fake)
    monkeypatch.setenv("SYSTEMROOT", str(tmp_path))
    with pytest.raises(BenchSkipped) as raised:
        system_scan.run(_context(tmp_path, Level.STANDARD, os_name="windows"))
    text = render(raised.value.args[0], "en")
    assert "30 minutes" in text and "Windows Update" in text


def test_a_final_backslash_is_refused(tmp_path: Path) -> None:
    with pytest.raises(ValueError):
        _ask(tmp_path, ["C:\\dir\\", "--next"])
