"""Tests for the choice of the GPU: one per PC, the same in every tool (core/gpus.py)."""

from __future__ import annotations

from pathlib import Path

import pytest

from benchsuite.core import gpus, other_gpus
from benchsuite.core.context import Context
from benchsuite.core.gpus import GpuChoice, GpuDevice
from benchsuite.core.i18n import Text
from benchsuite.core.model import (
    Benchmark,
    BenchUnsupported,
    Better,
    Level,
    Metric,
    Outcome,
    UsageError,
)
from benchsuite.domains.ai import llm
from benchsuite.domains.ai.llama_parse import Device
from benchsuite.domains.render.video_encode import encoder_is_certain, encoder_vendors
from benchsuite.parameters.render import GPU_VENDORS
from tests.helpers import make_context

IRIS = {
    "device": "Intel(R) Iris(R) Xe Graphics", "adapter_type": "IntegratedGPU", "vendor_id": 0x8086, "device_id": 1,
}  # fmt: skip
RTX = {
    "device": "NVIDIA GeForce RTX 4070", "adapter_type": "DiscreteGPU", "vendor_id": 0x10DE,
    "device_id": 2,
}  # fmt: skip
SOFTWARE = {"device": "Microsoft Basic Render Driver", "adapter_type": "CPU", "vendor_id": 5140}


def test_the_discrete_gpu_is_the_main_one_and_each_gpu_counts_once() -> None:
    by_api = [IRIS, RTX, IRIS, RTX, SOFTWARE]  # Vulkan, then Direct3D 12
    found = gpus.best_first(by_api)
    assert [g.name for g in found] == [RTX["device"], IRIS["device"]]


def test_opengl_does_not_add_a_gpu() -> None:
    opengl = {**RTX, "device": "NVIDIA GeForce RTX 4070/PCIe/SSE2", "adapter_type": "Unknown"}
    opengl["backend_type"] = "OpenGL"
    assert [g.kind for g in gpus.best_first([opengl, RTX])] == ["DiscreteGPU"]


def test_similar_names_are_different_gpus() -> None:
    """Found in review: "RTX 4070" swallowed "RTX 4070 Ti", which was then never listed."""
    ti = {**RTX, "device": "NVIDIA GeForce RTX 4070 Ti", "device_id": 3}
    found = gpus.best_first([RTX, ti])
    assert len(found) == 2
    assert [g.is_adapter(ti) for g in found] == [False, True]


def test_one_amd_gpu_on_linux_counts_once() -> None:
    """Names as Mesa builds them (written from its format, not recorded on a Linux PC)."""
    amd = {"adapter_type": "IntegratedGPU", "vendor_id": 0x1002}
    vulkan = {**amd, "device": "AMD Radeon 780M (RADV PHOENIX)", "device_id": 0x15BF}
    opengl = {**amd, "device": "AMD Radeon 780M (radeonsi, phoenix, LLVM 17)"}
    found = gpus.best_first([opengl | {"backend_type": "OpenGL"}, vulkan])
    assert [g.name for g in found] == [vulkan["device"]]
    assert GpuChoice(found[0], found).find(["AMD Radeon 780M Graphics"]) == 0


def test_a_gpu_named_differently_by_two_apis_is_one() -> None:
    found = gpus.best_first([RTX, {**RTX, "device": "NVIDIA RTX 4070 (D3D12)"}])
    assert len(found) == 1


def _pc(*names: str) -> tuple[GpuDevice, ...]:
    return tuple(GpuDevice(n, "DiscreteGPU", 0) for n in names)


def test_choosing_by_part_of_the_name() -> None:
    pc = gpus.best_first([IRIS, RTX])
    assert gpus.choose((), "") is None
    for wanted in ("", "all", " ALL "):
        choice = gpus.choose(pc, wanted)
        assert choice is not None and choice.main.name == RTX["device"]
    chosen = gpus.choose(pc, "iris xe")
    assert chosen is not None and chosen.main.name == IRIS["device"] and chosen.present == pc
    assert [o.main.name for o in chosen.others] == [RTX["device"]] and chosen.others[0].extra


@pytest.mark.parametrize("wanted", ["radeon", "rtx", "()"])
def test_a_name_that_is_missing_or_ambiguous_is_an_error(wanted: str) -> None:
    with pytest.raises(UsageError):
        gpus.choose(_pc("NVIDIA GeForce RTX 4070", "NVIDIA GeForce RTX 3060"), wanted)


def test_an_exact_name_wins_over_a_longer_one() -> None:
    pc = _pc("NVIDIA GeForce RTX 4070 Ti", "NVIDIA GeForce RTX 4070")
    choice = gpus.choose(pc, "nvidia geforce rtx 4070")
    assert choice is not None and choice.main == pc[1]
    assert choice.find([g.name for g in pc]) == 1


def test_finding_the_gpu_in_the_list_of_another_tool() -> None:
    def find(name: str, *names: str) -> int | None:
        return GpuChoice(_pc(name)[0], ()).find(names)

    assert find("AMD Radeon 780M Graphics", "AMD Radeon 780M Graphics (RADV PHOENIX)") == 0
    assert find("Apple M1 Pro", "Accelerate", "Apple M1 Pro") == 1  # llama.cpp lists the BLAS too
    assert find("Intel(R) Arc(TM) B390 GPU", "Intel Arc B390 GPU") == 0
    assert find("NVIDIA GeForce RTX 4070", "Intel(R) Iris(R) Xe Graphics") is None
    assert find("AMD Radeon", "AMD Radeon A", "AMD Radeon B") is None  # not guessed


def test_one_gpu_in_the_pc_and_in_the_tool_is_the_same_gpu() -> None:
    pc = _pc("AMD Radeon 780M Graphics")
    assert GpuChoice(pc[0], pc).find(["AMD Unknown (RADV PHOENIX)"]) == 0


RADEON = GpuDevice("AMD Radeon RX 7800 XT", "DiscreteGPU", 0x1002)
IGPU = GpuDevice("AMD Radeon 780M Graphics", "IntegratedGPU", 0x1002)
NVIDIA = GpuDevice("NVIDIA GeForce RTX 4070", "DiscreteGPU", 0x10DE)
APPLE = GpuDevice("Apple M1 Pro", "IntegratedGPU", 0)


def test_video_uses_the_encoder_of_the_chosen_gpu() -> None:
    assert encoder_vendors(None) == GPU_VENDORS
    assert encoder_vendors(GpuChoice(APPLE, (APPLE,))) == GPU_VENDORS  # vendor not known
    assert encoder_vendors(GpuChoice(NVIDIA, (NVIDIA, IGPU))) == ("nvenc",)
    assert encoder_vendors(GpuChoice(IGPU, (NVIDIA, IGPU))) == ("amf",)
    assert encoder_vendors(GpuChoice(IGPU, (RADEON, IGPU))) == ()  # would measure the first one
    assert encoder_is_certain(GpuChoice(NVIDIA, (NVIDIA, IGPU)))
    assert not encoder_is_certain(GpuChoice(RADEON, (RADEON, IGPU)))
    assert encoder_is_certain(GpuChoice(APPLE, (APPLE,)))
    assert not encoder_is_certain(GpuChoice(APPLE, (APPLE, IGPU)))


def _bench(ctx: Context) -> Outcome:
    assert ctx.gpu is not None and ctx.gpu_only
    if ctx.gpu.main == APPLE:
        raise RuntimeError("driver lost")
    if ctx.gpu.main == IGPU:
        raise BenchUnsupported("not here")
    return Outcome([Metric.of("fps", "Frames", "fps", Better.HIGHER, [10.0, 12.0, 11.0])])


def test_the_other_gpus_are_facts_never_metrics(tmp_path: Path) -> None:
    ctx = make_context(tmp_path)
    ctx.gpu = GpuChoice(NVIDIA, (NVIDIA, RADEON, IGPU, APPLE))
    main = Outcome([Metric.of("fps", "Frames", "fps", Better.HIGHER, 100.0)])
    bench = Benchmark("gpu.x", "gpu", Level.QUICK, _bench, per_gpu=True)
    out = other_gpus.add_to(main, bench, ctx)
    assert out.metrics == main.metrics
    ok, unsupported, broken = out.info["other_gpus"]
    assert (ok["gpu"], ok["value"], ok["samples"]) == (RADEON.name, 11.0, 3)
    assert unsupported["value"] is None and unsupported["notes"] == "not here"
    assert "driver lost" in broken["notes"]


def test_llama_devices_follow_the_choice(tmp_path: Path) -> None:
    devices = [Device("Vulkan0", IGPU.name, 1, 1), Device("Vulkan1", NVIDIA.name, 1, 1)]
    ctx, notes = make_context(tmp_path), list[Text]()
    assert llm._chosen(ctx, devices, notes) == devices[0]
    ctx.gpu = GpuChoice(NVIDIA, (NVIDIA, IGPU))
    assert llm._chosen(ctx, devices, notes) == devices[1]
    assert not notes
    ctx.gpu = GpuChoice(RADEON, (RADEON, IGPU))
    assert llm._chosen(ctx, devices, notes) is None and notes
