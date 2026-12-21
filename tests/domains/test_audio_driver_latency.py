"""audio.driver_latency: reading the ETW probe's output, metrics, findings, cleanup on failure."""

from __future__ import annotations

import dataclasses
import json
import re
from pathlib import Path
from typing import Any

import pytest

from benchsuite.core import elevate, native, proc
from benchsuite.core.i18n import T, render
from benchsuite.core.model import BenchSkipped, Level, Severity
from benchsuite.domains.audio import driver_latency
from benchsuite.parameters.audio import DRIVER_EXEC_WARN_US, DRIVER_OVER_US
from benchsuite.report import guides
from tests.helpers import make_context

SAMPLE = Path(__file__).parent / "samples" / "etwdpc.json"
PROBE_SOURCE = Path(__file__).parents[2] / "native" / "windows" / "etwdpc.c"


def sample() -> dict[str, Any]:
    data: dict[str, Any] = json.loads(SAMPLE.read_text("utf-8"))
    return data


def _with_driver(name: str, dpc_max: float, isr_max: float = 0.0) -> dict[str, Any]:
    """The recorded output plus one driver of known times (constructed for the test)."""
    data = sample()
    over = [int(dpc_max > v) for v in data["over_us"]]
    data["drivers"] = [
        *data["drivers"],
        {
            "name": name,
            "dpc_count": 1, "dpc_max_us": dpc_max, "dpc_total_us": dpc_max, "dpc_over": over,
            "isr_count": 0, "isr_max_us": isr_max, "isr_total_us": 0.0, "isr_over": [0] * len(over),
        },
    ]  # fmt: skip
    return data


def _context(tmp_path: Path, *, admin: bool) -> Any:
    ctx = make_context(tmp_path, Level.QUICK)
    ctx.raw_dir.mkdir(parents=True, exist_ok=True)
    return dataclasses.replace(ctx, platform=dataclasses.replace(ctx.platform, is_admin=admin))


def _elevation(monkeypatch: pytest.MonkeyPatch, status: dict[str, Any], write: str = "") -> None:
    """The Windows prompt, answered as `status` says; `write` is what the probe left in --out.
    The probe is unsigned, as one compiled on this PC is."""
    monkeypatch.setattr(
        elevate, "_publisher", lambda exe, _f: T("runner.admin_unsigned", program=exe.name)
    )

    def fake_run(args: list[str], **kwargs: Any) -> proc.ProcResult:
        out = Path(json.loads(kwargs["env"]["BENCH_ELEVATE_ARGS"])[-1])
        if write:
            out.write_text(write, "utf-8")
        if status.get("exit"):
            out.with_name(out.name + ".err").write_text("etwdpc: StartTrace (error 5)", "utf-8")
        return proc.ProcResult(tuple(args), 0, json.dumps(status), "", 0.1)

    monkeypatch.setattr(driver_latency, "_probe", lambda _ctx: Path("etwdpc.exe"))
    monkeypatch.setattr(proc, "run", fake_run)


def test_without_rights_only_the_probe_asks_for_them(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _elevation(monkeypatch, {"status": "done", "exit": 0}, SAMPLE.read_text("utf-8"))
    outcome = driver_latency.run(_context(tmp_path, admin=False))
    assert {m.key for m in outcome.metrics} >= {"dpc_window_max_us", "isr_window_max_us"}


def test_no_on_the_prompt_skips_with_the_reason(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _elevation(monkeypatch, {"status": "declined", "error": "The operation was canceled"})
    with pytest.raises(BenchSkipped) as info:
        driver_latency.run(_context(tmp_path, admin=False))
    assert "not granted" in render(info.value.args[0], "en")


def test_an_elevated_probe_error_reaches_the_caller(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _elevation(monkeypatch, {"status": "done", "exit": 2})
    with pytest.raises(proc.ProcessError, match="StartTrace"):
        driver_latency.run(_context(tmp_path, admin=False))


def test_elevated_arguments_never_carry_quotes(tmp_path: Path) -> None:
    with pytest.raises(ValueError):
        elevate.run_as_admin(
            Path("x.exe"),
            ['a" & calc'],
            is_admin=False,
            purpose="test",
            say=lambda _t: None,
            timeout_s=1,
            log_to=tmp_path / "l",
        )


def test_the_terminal_says_who_asks_and_why_before_the_prompt(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    said: list[str] = []
    _elevation(monkeypatch, {"status": "done", "exit": 0}, SAMPLE.read_text("utf-8"))
    ctx = dataclasses.replace(_context(tmp_path, admin=False), progress=said.append)
    driver_latency.run(ctx)
    prompt = next(render(t, "it") for t in said if "bench-suite" in render(t, "it"))
    assert "Sconosciuto" in prompt and "10 s" in prompt


def test_recorded_output_reads_into_metrics() -> None:
    data = sample()
    keys = {m.key for m in driver_latency.metrics(data)}
    assert keys == {
        "dpc_window_max_us",
        "isr_window_max_us",
        "dpc_long_per_min",
        "isr_long_per_min",
    }
    (dpc,) = [m for m in driver_latency.metrics(data) if m.key == "dpc_window_max_us"]
    assert len(dpc.samples) == data["windows"]  # one worst call per window, not one maximum
    assert driver_latency.table(data)[0]["driver"] == driver_latency.slowest(data)[0]["name"]


def test_a_slow_driver_is_named_with_its_times() -> None:
    data = _with_driver("rtwlane.sys", DRIVER_EXEC_WARN_US * 40)
    found = {f.id: f for f in driver_latency.findings(data)}
    slow = found["audio.driver_latency_high"]
    assert slow.severity is Severity.WARNING
    assert "rtwlane.sys" in render(slow.message, "it")
    assert "20000" in render(slow.evidence, "en")
    assert guides.guide_for(slow.id, "windows").id == "driver_latency"  # type: ignore[union-attr]
    for text in (slow.message, slow.evidence, slow.recommendation, slow.source):
        assert render(text, "en") and render(text, "it")


def test_a_fast_pc_has_no_driver_finding() -> None:
    data = sample()
    data["drivers"] = [{**r, "dpc_max_us": 10.0, "isr_max_us": 5.0} for r in data["drivers"]]
    assert "audio.driver_latency_high" not in {f.id for f in driver_latency.findings(data)}


def test_lost_events_are_said_not_hidden() -> None:
    data = {**sample(), "events_lost": 12}
    (partial,) = [f for f in driver_latency.findings(data) if f.id == "audio.driver_trace_partial"]
    assert "12" in render(partial.evidence, "en")


def test_unknown_addresses_have_a_name() -> None:
    data = _with_driver("", DRIVER_EXEC_WARN_US * 40)
    (slow,) = [f for f in driver_latency.findings(data) if f.id == "audio.driver_latency_high"]
    assert "no loaded driver" in render(slow.evidence, "en")


def test_probe_args_match_the_c_options(tmp_path: Path) -> None:
    source = PROBE_SOURCE.read_text("utf-8")
    options = set(re.findall(r'strcmp\(argv\[i\], "(--[a-z-]+)"\)', source))
    args = driver_latency.probe_args(make_context(tmp_path, Level.QUICK))
    assert {a for a in args if a.startswith("--")} <= options
    assert args[args.index("--over-us") + 1].startswith(f"{DRIVER_OVER_US[0]}")


def test_a_failed_trace_stops_its_session_and_reports_the_error(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    stops: list[list[str]] = []

    def hung(_args: list[str], **_: Any) -> proc.ProcResult:
        raise proc.ProcessError("etwdpc timed out")

    def stop(_exe: Path, args: list[str], **_: Any) -> dict[str, Any]:
        stops.append(args)
        return {"stopped": True}

    monkeypatch.setattr(driver_latency, "_probe", lambda _ctx: tmp_path / "etwdpc.exe")
    monkeypatch.setattr(proc, "run", hung)
    monkeypatch.setattr(native, "run_json", stop)
    with pytest.raises(proc.ProcessError, match="timed out"):
        driver_latency.run(_context(tmp_path, admin=True))
    assert stops == [["--session", "bench-suite-driver-latency", "--stop"]]


def test_a_host_module_points_to_the_drivers_it_runs() -> None:
    data = _with_driver("Wdf01000.sys", DRIVER_EXEC_WARN_US * 40)
    (slow,) = [f for f in driver_latency.findings(data) if f.id == "audio.driver_latency_high"]
    assert "KMDF" in render(slow.message, "en")


def test_windows_have_the_same_length_at_every_level(tmp_path: Path) -> None:
    lengths = set()
    for level in (Level.QUICK, Level.STANDARD, Level.DEEP):
        args = driver_latency.probe_args(make_context(tmp_path, level))
        seconds = float(args[args.index("--seconds") + 1])
        lengths.add(seconds / int(args[args.index("--windows") + 1]))
        assert int(args[args.index("--windows") + 1]) <= 64  # MAX_WINDOWS in the probe
    assert len(lengths) == 1


def test_the_trace_error_survives_a_failed_stop(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def hung(_args: list[str], **_: Any) -> proc.ProcResult:
        raise proc.ProcessError("etwdpc timed out")

    def stop(_exe: Path, _args: list[str], **_: Any) -> dict[str, Any]:
        raise proc.ProcessError("stop refused")

    monkeypatch.setattr(driver_latency, "_probe", lambda _ctx: tmp_path / "etwdpc.exe")
    monkeypatch.setattr(proc, "run", hung)
    monkeypatch.setattr(native, "run_json", stop)
    with pytest.raises(proc.ProcessError, match=r"timed out.*stop refused"):
        driver_latency.run(_context(tmp_path, admin=True))
