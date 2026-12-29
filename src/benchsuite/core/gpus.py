"""Which GPUs this PC has and which one a run tests, the same for every benchmark.

Each tool lists GPUs its own way (WebGPU by graphics API, llama.cpp by Vulkan or Metal device,
Blender by compute API) and in its own order: left alone, two tests could measure two different
GPUs and their scores would be mixed. The choice is made once, here, and each tool's list is
searched for that GPU **by name**.

Assumptions: a GPU has the same name in every tool, apart from trademark signs and suffixes
such as a driver name (seen on Intel, AMD and Apple); two identical cards cannot be told apart,
so the first one a tool lists is tested.
"""

from __future__ import annotations

import importlib
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, replace
from typing import Any

from benchsuite.core.i18n import T
from benchsuite.core.model import UsageError
from benchsuite.core.names import find, same, words
from benchsuite.parameters.gpu import ADAPTER_TYPE_PREFERENCE, ALL_GPUS


@dataclass(frozen=True)
class GpuDevice:
    name: str
    kind: str  # WebGPU adapter type: DiscreteGPU, IntegratedGPU…
    vendor_id: int  # PCI vendor; 0 when the system does not say (Metal)
    device_id: int = 0  # PCI device, the same for two identical cards; 0 = not known

    def is_adapter(self, info: Mapping[str, Any]) -> bool:
        """Is a WebGPU adapter this GPU? By PCI ids, else by name (each API may write its own)."""
        other = _device(info)
        ids = (self.vendor_id, self.device_id)
        if 0 not in ids and ids == (other.vendor_id, other.device_id):
            return True
        return same(self.name, other.name)


def _device(info: Mapping[str, Any]) -> GpuDevice:
    return GpuDevice(
        str(info.get("device") or ""),
        str(info.get("adapter_type") or "Unknown"),
        int(info.get("vendor_id") or 0),
        int(info.get("device_id") or 0),
    )


@dataclass(frozen=True)
class GpuChoice:
    """The GPU to test and every GPU present. `extra`: a further GPU of `--gpu all`, whose
    numbers are shown but stay out of scores (tests then skip their CPU part)."""

    main: GpuDevice
    present: tuple[GpuDevice, ...]
    extra: bool = False

    @property
    def others(self) -> tuple[GpuChoice, ...]:
        return tuple(replace(self, main=g, extra=True) for g in self.present if g != self.main)

    def find(self, names: Sequence[str]) -> int | None:
        """Position of the chosen GPU in a tool's list; None: that tool does not see it. One GPU
        in the PC and one in the list are the same GPU, whatever the tool calls it."""
        if len(self.present) == 1 and len(names) == 1:
            return 0
        return find(self.main.name, names)


def best_first(adapters: Iterable[Mapping[str, Any]]) -> tuple[GpuDevice, ...]:
    """The physical GPUs behind WebGPU adapters: software renderers left out, one entry for a
    GPU listed by several graphics APIs, discrete ones first, then in the system's order.
    OpenGL counts only alone: it has no PCI ids and other names for the same GPUs (Mesa:
    "AMD Radeon 780M (radeonsi, phoenix, …)" next to Vulkan's "… (RADV PHOENIX)")."""
    hardware = [a for a in adapters if a.get("adapter_type") != "CPU" and a.get("device")]
    modern = [a for a in hardware if not str(a.get("backend_type")).startswith("OpenGL")]
    found: list[GpuDevice] = []
    for info in modern or hardware:
        if not any(g.is_adapter(info) for g in found):
            found.append(_device(info))
    return tuple(sorted(found, key=lambda g: _kind_rank(g.kind)))


def _kind_rank(kind: str) -> int:
    known = ADAPTER_TYPE_PREFERENCE
    return known.index(kind) if kind in known else len(known)


def present() -> tuple[GpuDevice, ...]:
    """The GPUs of this PC, the main one first. Raises ImportError or OSError without wgpu,
    RuntimeError when the driver cannot be asked."""
    wgpu = importlib.import_module("wgpu")
    return best_first(a.info for a in wgpu.gpu.enumerate_adapters_sync())


def choose(gpus: tuple[GpuDevice, ...], wanted: str) -> GpuChoice | None:
    """`wanted`: empty or "all" (the main GPU), or part of a name. None: this PC has no GPU."""
    text = wanted.strip()
    if text.lower() in ("", ALL_GPUS):
        return GpuChoice(gpus[0], gpus) if gpus else None
    want = words(text)
    exact = [g for g in gpus if want and words(g.name) == want]
    matches = exact or [g for g in gpus if want and want in words(g.name)]
    if len(matches) == 1:
        return GpuChoice(matches[0], gpus)
    names = [g.name for g in matches or gpus] or ["—"]
    raise UsageError(T("gpus.ambiguous" if matches else "gpus.not_found", wanted=text, gpus=names))
