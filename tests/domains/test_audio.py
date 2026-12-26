"""Tests of the audio domain: probe report, signal analysis, device selection."""

from __future__ import annotations

import importlib
import json
import os
import re
import sys
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import numpy as np
import pytest

from benchsuite.core import native, platform, registry, runner
from benchsuite.core.context import Options
from benchsuite.core.i18n import Text, render
from benchsuite.core.model import BenchSkipped, BenchUnsupported, Level, Severity
from benchsuite.domains.audio import devices, dsp_rt, rt_report, signals
from benchsuite.domains.audio.device_stream import interval_jitter_us
from benchsuite.parameters.audio import DROPOUT_TONE_HZ, LOOPBACK_MIN_PEAK_RATIO
from benchsuite.report import guides
from tests.helpers import make_context

SAMPLES = Path(__file__).parent / "samples"
RATE = 48_000
PROBE_SOURCE = Path(__file__).parents[2] / "native" / "portable" / "audiort.c"


def probe_sample() -> dict[str, Any]:
    data: dict[str, Any] = json.loads((SAMPLES / "audio_rt_probe.json").read_text("utf-8"))
    return data


# --- audio real-time probe report ---------------------------------------------------------------


def test_probe_sample_metrics() -> None:
    keys = {m.key for m in rt_report.metrics(probe_sample())}
    for buf in (32, 64, 128, 256, 512, 1024):
        assert {f"b{buf}_done_p99_pct", f"b{buf}_done_p999_pct", f"b{buf}_misses"} <= keys
    assert {"chains_64", "chains_128", "chains_256", "timer_late_p999_us"} <= keys
    assert {"dpc_cpu_max_baseline_pct", "isr_cpu_max_load_pct"} <= keys


def test_probe_sample_findings() -> None:
    found = {f.id: f for f in rt_report.findings(probe_sample())}
    # recorded run (C engine, Windows, on battery): misses at 32, 64 and 128 samples, 1632 µs
    # timer p99.9, 12.5% DPC on one core
    assert found["audio.deadline_misses"].severity is Severity.WARNING
    assert "64 samples" in render(found["audio.deadline_misses"].evidence, "en")
    assert "64 campioni" in render(found["audio.deadline_misses"].evidence, "it")
    assert "audio.timer_jitter" in found
    assert "audio.dpc_isr_high" in found


def _with_misses(misses: dict[int, int]) -> dict[str, Any]:
    data = probe_sample()
    for run in data["runs"]:
        for step in run["ladder"]:
            step["misses"] = misses.get(step["buffer"], 0)
            step.update(load_avg_pct=data["load_pct"], load_p50_pct=data["load_pct"])
    data["timer"]["late_us_p999"] = 100.0
    data.pop("dpc")
    return data


def test_no_findings_on_a_clean_machine() -> None:
    assert rt_report.findings(_with_misses({})) == []


def test_misses_above_128_are_critical() -> None:
    (finding,) = rt_report.findings(_with_misses({256: 3, 64: 10}))
    assert finding.severity is Severity.CRITICAL
    assert "256 samples: 3" in render(finding.evidence, "en")


def test_misses_only_at_large_buffers_are_not_reported() -> None:
    assert rt_report.findings(_with_misses({512: 5, 1024: 1})) == []


def _with_load(avg: float, p50: float) -> dict[str, Any]:
    data = _with_misses({})
    for run in data["runs"]:
        for step in run["ladder"]:
            step.update(load_avg_pct=avg, load_p50_pct=p50)
    return data


def test_os_names_the_driver_time_and_the_advice() -> None:
    linux = {**probe_sample(), "os": "linux"}
    linux["rt_priority"] = {"api": "sched_fifo", "granted": False, "error": "SCHED_FIFO 88: EPERM"}
    found = {f.id: f for f in rt_report.findings(linux)}
    assert "audio.dpc_isr_high" in {f.id for f in rt_report.findings(probe_sample())}
    assert "audio.dpc_isr_high" not in found  # no sourced threshold for Linux softirq time
    assert "EPERM" in render(found["audio.rt_priority_refused"].evidence, "en")
    windows = {**probe_sample(), "rt_priority": {"api": "mmcss_pro_audio", "granted": False}}
    (refused,) = [f for f in rt_report.findings(windows) if f.id == "audio.rt_priority_refused"]
    assert "no reason" in render(refused.evidence, "en")
    assert guides.guide_for(refused.id, "windows").id == "windows_defaults"  # type: ignore[union-attr]
    assert guides.guide_for(refused.id, "linux").id == "linux_realtime"  # type: ignore[union-attr]
    darwin = {**probe_sample(), "os": "darwin"}
    darwin.pop("dpc")
    for finding in rt_report.findings(darwin):
        for lang in ("en", "it"):
            assert render(finding.recommendation, lang) and render(finding.source, lang)
    linux_keys = {m.key for m in rt_report.metrics(linux)}
    windows_keys = {m.key for m in rt_report.metrics(probe_sample())}
    driver = {k for k in windows_keys if k.startswith(("dpc_", "isr_"))}
    # the engine's metrics compare across systems; driver time is another quantity on Linux
    assert linux_keys - windows_keys == {
        k.replace("dpc_", "softirq_").replace("isr_", "irq_") for k in driver
    }
    assert windows_keys - linux_keys == driver
    assert any("softirq" in render(m.title, "en") for m in rt_report.metrics(linux))
    refused_darwin = {**darwin, "rt_priority": {"api": "time_constraint", "granted": False}}
    some_refused = {**probe_sample(), "rt_priority_every_thread": False}
    (partial,) = [
        f for f in rt_report.findings(some_refused) if f.id == "audio.rt_priority_refused"
    ]
    assert "only to some" in render(partial.message, "en")
    note = {m.key: m for m in rt_report.metrics(some_refused)}["chains_64"].note
    assert "some of them" in render(note, "en")
    refused_cases = {
        "windows": windows, "linux": linux, "darwin": refused_darwin,
    }  # fmt: skip
    for name, data in refused_cases.items():
        note = {m.key: m for m in rt_report.metrics(data)}["chains_64"].note
        for lang, phrase in (("en", "normal priority"), ("it", "priorità normale")):
            text = render(note, lang)
            assert phrase in text, name
            assert not any(t in text for t in ("MMCSS", "SCHED_FIFO", "time-constraint")), name
    chains = {m.key: m for m in rt_report.metrics(probe_sample())}["chains_64"]
    assert "MMCSS" in render(chains.note, "en")
    linux_granted = {**linux, "rt_priority": {"api": "sched_fifo", "granted": True}}
    chains_linux = {m.key: m for m in rt_report.metrics(linux_granted)}["chains_64"]
    assert "SCHED_FIFO" in render(chains_linux.note, "en")
    chains_darwin = {m.key: m for m in rt_report.metrics(darwin)}["chains_64"]
    assert "time-constraint" in render(chains_darwin.note, "en")


def test_achieved_load_is_reported_and_checked() -> None:
    on_target = _with_load(41.0, 40.0)
    assert "b128_load_avg_pct" in {m.key for m in rt_report.metrics(on_target)}
    assert rt_report.findings(on_target) == []
    (finding,) = rt_report.findings(_with_load(58.0, 41.0))
    assert finding.id == "audio.dsp_load_off_target" and finding.severity is Severity.INFO
    assert "58.0%" in render(finding.evidence, "en")


def test_findings_render_in_both_languages() -> None:
    for finding in rt_report.findings(probe_sample()):
        for lang in ("en", "it"):
            for text in (finding.message, finding.evidence, finding.recommendation, finding.source):
                assert render(text, lang)
    for metric in rt_report.metrics(probe_sample()):
        assert render(metric.title, "it")
        render(metric.note, "en")


def test_missing_portaudio_says_how_to_fix(monkeypatch: pytest.MonkeyPatch) -> None:
    def broken(_name: str) -> None:
        raise OSError("PortAudio library not found")

    monkeypatch.setattr(importlib, "import_module", broken)
    monkeypatch.setattr(sys, "platform", "linux")
    with pytest.raises(BenchUnsupported) as info:
        devices.load_sounddevice()
    reason = info.value.args[0]
    assert isinstance(reason, Text)
    assert "libportaudio2" in render(reason, "en") and "libportaudio2" in render(reason, "it")


def test_probe_args_match_the_c_options(tmp_path: Path) -> None:
    args = dsp_rt.probe_args(make_context(tmp_path, Level.STANDARD))
    source = PROBE_SOURCE.read_text("utf-8")
    table = source[
        source.index("static const char *keys[]") : source.index(
            "};", source.index("static const char *keys[]")
        )
    ]
    known = set(re.findall(r'"([a-z-]+)"', table))
    passed = {a[2:] for a in args[::2]}
    assert passed == known


# --- signals -------------------------------------------------------------------------------


def _sweep() -> np.ndarray[Any, Any]:
    sweep = signals.exp_sweep(RATE, 0.3, 50.0, 16_000.0, 0.25, 0.005)
    return signals.pad(sweep, RATE, 0.2, 0.3)


@pytest.mark.parametrize("delay", [0, 1, 157, 4801])
def test_estimate_delay_finds_the_exact_lag(delay: int) -> None:
    played = _sweep()
    rng = np.random.default_rng(1)
    recorded = 0.5 * np.concatenate([np.zeros(delay), played])[: len(played) + delay]
    recorded = recorded + rng.normal(0, 1e-3, len(recorded))
    assert signals.estimate_delay(played, recorded, LOOPBACK_MIN_PEAK_RATIO) == delay


def test_estimate_delay_rejects_noise_only() -> None:
    rng = np.random.default_rng(2)
    noise = rng.normal(0, 1e-2, len(_sweep()) + 2000)
    assert signals.estimate_delay(_sweep(), noise, LOOPBACK_MIN_PEAK_RATIO) is None


def test_estimate_delay_rejects_silence() -> None:
    assert signals.estimate_delay(_sweep(), np.zeros(1000), LOOPBACK_MIN_PEAK_RATIO) is None


def _tone_recording() -> np.ndarray[Any, Any]:
    tone = signals.tone(RATE, 2.0, DROPOUT_TONE_HZ, 0.25, 0.005)
    rec = signals.pad(tone, RATE, 0.1, 0.1)
    return rec + np.random.default_rng(3).normal(0, 1e-4, len(rec))


def test_clean_tone_has_no_dropouts() -> None:
    assert signals.detect_dropouts(_tone_recording(), DROPOUT_TONE_HZ, RATE) == []


def test_zeroed_block_is_one_dropout() -> None:
    rec = _tone_recording()
    rec[50_000:50_064] = 0.0
    events = signals.detect_dropouts(rec, DROPOUT_TONE_HZ, RATE)
    assert len(events) == 1
    assert abs(events[0] - 50_000) <= 2


@pytest.mark.parametrize("skip", [1, 32, 64, 128, 441, 480, 1024])
def test_skipped_samples_are_one_dropout(skip: int) -> None:
    rec = _tone_recording()
    rec = np.concatenate([rec[:60_000], rec[60_000 + skip :]])
    events = signals.detect_dropouts(rec, DROPOUT_TONE_HZ, RATE)
    assert len(events) == 1
    assert abs(events[0] - 60_000) <= 2


def test_dropout_detector_handles_silence() -> None:
    assert signals.detect_dropouts(np.zeros(RATE), DROPOUT_TONE_HZ, RATE) == []


def test_strongest_channel_picks_the_connected_input() -> None:
    data = np.zeros((100, 2))
    data[:, 1] = 1.0
    assert signals.strongest_channel(data)[0] == 1.0


# --- device stream statistics ----------------------------------------------------------------


def test_interval_jitter_against_nominal_period() -> None:
    period = 128 / RATE
    entry = np.array([0.0, period, 2 * period + 0.001, 3 * period])
    frames = np.array([128, 128, 128, 128], dtype=np.int64)
    jitter = interval_jitter_us(entry, frames, RATE)
    assert jitter == pytest.approx([0.0, 1000.0, 1000.0], abs=1e-6)


# --- device selection with a fake PortAudio ---------------------------------------------------


def _fake_sd() -> SimpleNamespace:
    devs = [
        {
            "name": "Speakers (Realtek)",
            "hostapi": 0,
            "max_output_channels": 2,
            "max_input_channels": 0,
            "default_samplerate": 44100.0,
        },
        {
            "name": "Speakers (Realtek)",
            "hostapi": 1,
            "max_output_channels": 2,
            "max_input_channels": 0,
            "default_samplerate": 48000.0,
        },
        {
            "name": "Focusrite USB",
            "hostapi": 1,
            "max_output_channels": 2,
            "max_input_channels": 2,
            "default_samplerate": 48000.0,
        },
    ]
    apis = [
        {"name": "MME", "default_output_device": 0, "default_input_device": -1},
        {"name": "Windows WASAPI", "default_output_device": 1, "default_input_device": 2},
    ]
    return SimpleNamespace(
        query_devices=lambda i=None: devs if i is None else devs[i],
        query_hostapis=lambda i=None: apis if i is None else apis[i],
    )


def test_default_output_prefers_wasapi() -> None:
    ep = devices.find(_fake_sd(), "", "output")
    assert (ep.index, ep.host_api) == (1, "Windows WASAPI")


def test_named_device_and_input() -> None:
    sd = _fake_sd()
    assert devices.find(sd, "focusrite", "input").index == 2
    assert devices.find(sd, "2", "output").name == "Focusrite USB"


def test_missing_device_is_skipped() -> None:
    with pytest.raises(BenchSkipped):
        devices.find(_fake_sd(), "RME", "output")


# --- hardware ---------------------------------------------------------------------------------


@pytest.mark.hardware
def test_dsp_rt_runs_here(tmp_path: Path) -> None:
    """Needs zig in the real .bench (downloaded by any run of audio.dsp_rt)."""
    bench = Path(__file__).parents[2] / ".bench"
    if not (bench / "tools" / "zig").is_dir():
        pytest.skip("zig not downloaded: run audio.dsp_rt once")
    out = dsp_rt.run(make_context(tmp_path, Level.QUICK, bench_root=bench))
    assert "chains_128" in {m.key for m in out.metrics}


@pytest.mark.hardware
@pytest.mark.skipif(sys.platform != "win32", reason="MMCSS refuses a second request")
def test_real_time_priority_is_reported_in_every_repetition(tmp_path: Path) -> None:
    """From the second repetition the engine asked Windows for a priority its main thread already
    had, was refused, and called the whole run "not real-time"."""
    bench = Path(__file__).parents[2] / ".bench"
    if not (bench / "tools" / "zig").is_dir():
        pytest.skip("zig not downloaded: run audio.dsp_rt once")
    ctx = make_context(tmp_path, Level.QUICK, bench_root=bench)
    ctx.raw_dir.mkdir(parents=True, exist_ok=True)
    args = dsp_rt.probe_args(ctx)
    args[args.index("--runs") + 1] = "2"
    data = dsp_rt._run_probe(ctx, args)
    assert data["rt_priority"]["granted"] and data["rt_priority_every_thread"]


# --- PC test vs device test -----------------------------------------------------------------


def test_device_tests_run_only_on_a_named_device() -> None:

    reg, info = registry.load(), platform.current()
    plain = runner.plan(reg, Level.QUICK, info, Options(), domains=("audio",))
    pc_tests = {b.id for b in plain.runnable} - {"audio.driver_latency"}  # Windows only
    assert pc_tests == {"system.inventory", "audio.dsp_rt"}
    named = runner.plan(reg, Level.QUICK, info, Options(audio_device="MOTU"), domains=("audio",))
    assert "audio.device_stream" in {b.id for b in named.runnable}
    assert not any(b.scored for b in reg.benchmarks if b.id.startswith("audio.") and b.opt_in)


def test_asio_build_is_chosen_on_windows_only_while_importing(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    seen: list[str | None] = []

    def fake_import(_name: str) -> object:
        seen.append(os.environ.get("SD_ENABLE_ASIO"))
        return SimpleNamespace()

    monkeypatch.delenv("SD_ENABLE_ASIO", raising=False)
    monkeypatch.setattr(importlib, "import_module", fake_import)
    monkeypatch.setattr(sys, "platform", "win32")
    devices.load_sounddevice()
    monkeypatch.setattr(sys, "platform", "linux")
    devices.load_sounddevice()
    assert seen == ["1", None] and "SD_ENABLE_ASIO" not in os.environ


def test_editing_a_probe_header_rebuilds_the_probe(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:

    portable = tmp_path / "native" / "portable"
    portable.mkdir(parents=True)
    (portable / "p.c").write_text('#include "p_util.h"\n', "utf-8")
    header = portable / "p_util.h"
    header.write_text("int a;\n", "utf-8")
    monkeypatch.setattr(native, "repo_root", lambda: tmp_path)
    before = native.c_digest("p")
    header.write_text("int b;\n", "utf-8")
    assert native.c_digest("p") != before


def test_engine_version_follows_the_probe(tmp_path: Path) -> None:
    source = PROBE_SOURCE.read_text("utf-8")
    version = int(re.search(r"#define PROBE_VERSION (\d+)", source).group(1))  # type: ignore[union-attr]
    assert probe_sample()["probe_version"] == version
    ctx = make_context(tmp_path, Level.QUICK)
    assert dsp_rt.workload(ctx, version, True)["engine"] == f"audiort-c-{version}"
    # threads refused real-time scheduling are another workload, never compared with granted ones
    assert dsp_rt.workload(ctx, version, False) != dsp_rt.workload(ctx, version, True)


def test_probes_are_built_for_the_baseline_cpu_of_each_system() -> None:

    assert native.zig_target("win32", "AMD64") == "x86_64-windows-gnu"
    assert native.zig_target("linux", "aarch64") == "aarch64-linux-gnu"
    assert native.zig_target("darwin", "arm64") == "aarch64-macos"
    assert {"-target", "-ffp-contract=off"} <= set(native.c_flags())
    with pytest.raises(BenchUnsupported):
        native.zig_target("freebsd", "amd64")
