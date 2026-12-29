"""Verdict per use and list of tested devices: no answer without its measures."""

from __future__ import annotations

import dataclasses
from pathlib import Path
from typing import Any

import pytest

from benchsuite.core.i18n import SUPPORTED, catalog
from benchsuite.core.model import BenchResult, Better, Metric, Status
from benchsuite.core.results import RunMeta, RunRecord
from benchsuite.parameters.uses import TOKENS_S_1B_FOR_8B, USES
from benchsuite.report import devices, uses
from benchsuite.report.uses import Verdict

META = RunMeta(
    schema="2.0", tool_version="0", run_id="r", label="", level="standard", host="pc",
    started_at="2026-01-01T10:00:00+01:00", finished_at="", platform={"os": "windows"},
    options={}, selection=(), complete=True,
)  # fmt: skip


def _result(
    bench: str,
    metrics: dict[str, list[float]] | None = None,
    info: dict[str, Any] | None = None,
    conditions: dict[str, Any] | None = None,
) -> BenchResult:
    made = tuple(Metric.of(k, k, "s", Better.INFO, v) for k, v in (metrics or {}).items())
    return BenchResult(
        bench,
        bench.split(".", maxsplit=1)[0],
        Status.OK,
        "",
        made,
        info or {},
        (),
        "",
        1.0,
        conditions or {},
    )


def _record(*results: BenchResult) -> RunRecord:
    return RunRecord(META, results, Path("r"))


def _verdict(use_id: str, *results: BenchResult) -> Verdict:
    use = next(u for u in USES if u.id == use_id)
    return uses.judge(_record(*results), use).verdict


@pytest.mark.parametrize(
    ("at_128", "at_256", "expected"),
    [
        ([0, 0, 0], [0, 0, 0], Verdict.GOOD),
        ([0, 0, 1], [0, 0, 0], Verdict.FAIR),  # one bad repetition out of three is a dropout
        ([5, 5, 5], [0, 2, 0], Verdict.POOR),
    ],
)
def test_audio_counts_every_dropout(
    at_128: list[float], at_256: list[float], expected: Verdict
) -> None:
    ladder = _result("audio.dsp_rt", {"b128_misses": at_128, "b256_misses": at_256})
    assert _verdict("audio", ladder) is expected


def test_games_need_power_and_memory_speed() -> None:
    def gpu(flops: float, copy: float) -> BenchResult:
        return _result("gpu.compute", {"fp32_fma_gflops": [flops], "copy_bandwidth_gbs": [copy]})

    assert _verdict("games", gpu(9000, 400)) is Verdict.GOOD
    assert _verdict("games", gpu(9000, 30)) is Verdict.FAIR
    assert _verdict("games", gpu(500, 30)) is Verdict.POOR


def test_no_verdict_without_every_measure() -> None:
    assert _verdict("programming", _result("dev.compile_c", {"lua_njobs": [1]})) is Verdict.UNKNOWN
    busy = _result("audio.dsp_rt", {"b128_misses": [0]}, conditions={"background_cpu_pct": 95.0})
    assert _verdict("audio", busy) is Verdict.UNKNOWN
    slept = _result("audio.dsp_rt", {"b128_misses": [0]}, conditions={"standby_s": 30.0})
    assert _verdict("audio", slept) is Verdict.UNKNOWN
    assert uses.judge_all(_record(_result("cpu.compress"))) == []


def test_no_hardware_encoder_is_an_answer_but_untried_is_not() -> None:
    software = {"x264_1080p": [90.0]}
    none_works = _result("render.video_encode", software, {"hw_encoders": {"hevc": "none"}})
    assert _verdict("video", none_works) is Verdict.FAIR
    untried = _result("render.video_encode", software, {"hw_encoders": {}})
    assert _verdict("video", untried) is Verdict.UNKNOWN


def test_a_measured_model_replaces_the_estimate() -> None:
    fast = {"llama1b_gpu_tg128": [TOKENS_S_1B_FOR_8B * 2], "llama1b_cpu_tg128": [1.0]}
    assert _verdict("ai", _result("ai.llm", fast)) is Verdict.GOOD  # the better of GPU and CPU
    assert _verdict("ai", _result("ai.llm", {**fast, "llama8b_cpu_tg128": [2.0]})) is Verdict.FAIR
    assert _verdict("ai", _result("ai.llm", fast, {"llama8b_no_memory": True})) is Verdict.FAIR


@pytest.mark.parametrize("lang", SUPPORTED)
def test_every_verdict_has_its_texts(lang: str) -> None:
    texts = catalog(lang)
    for use in USES:
        for part in ("title", "good", "fair", "poor", "source"):
            assert texts[f"uses.{use.id}.{part}"]


def test_devices_left_out_are_listed() -> None:
    inventory = _result(
        "system.inventory",
        info={
            "disks": [
                {"model": "Fast SSD"},
                {"model": "Big HDD"},
                {"model": "Msft", "bus": "File Backed Virtual"},
            ],
            # A cloud drive is a volume without a disk: it is not a disk left out.
            "volumes": [{"drive": "C"}, {"drive": "G", "label": "Google Drive", "type": "Fixed"}],
            "audio_devices": [{"name": "Realtek(R) Audio"}],
        },
    )
    gpu = _result(
        "gpu.compute",
        info={
            "gpu_tested": "NVIDIA GeForce RTX 4070",
            "gpus_present": ["NVIDIA GeForce RTX 4070", "Intel(R) UHD Graphics", "AMD Radeon 780M"],
            "other_gpus": [
                {"gpu": "AMD Radeon 780M", "value": 1.0},
                {"gpu": "Intel(R) UHD Graphics", "value": None, "notes": "not here"},
            ],
        },
    )
    disk = _result(
        "storage.diskspd", info={"targets": [{"target": "C:", "disk_model": "Fast SSD"}]}
    )
    files = _result("storage.small_files", info={"targets": [{"target": "C:"}]})  # no model
    sound = _result("audio.dsp_rt")
    record = _record(inventory, gpu, files, disk, sound)
    found = {d.kind: d for d in devices.devices(record)}
    assert found["gpu"].used == ("NVIDIA GeForce RTX 4070",)
    assert found["gpu"].extra == ("AMD Radeon 780M",)
    assert found["gpu"].unused == ("Intel(R) UHD Graphics",)
    assert (found["disk"].used, found["disk"].unused) == (("Fast SSD",), ("Big HDD",))
    assert found["audio"].used == () and found["audio"].unused == ("Realtek(R) Audio",)
    assert "Big HDD" in devices.section(record) and "Google" not in devices.section(record)
    only_scan = dataclasses.replace(record, results=(inventory,))
    assert devices.section(only_scan) == "" and devices.markdown(only_scan) == []
