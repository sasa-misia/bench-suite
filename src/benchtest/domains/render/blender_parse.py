"""Parsing of the Blender Open Data launcher output (`devices`, `benchmark --json`)."""

from __future__ import annotations

import json
from dataclasses import dataclass
from typing import Any


@dataclass(frozen=True)
class Device:
    name: str
    type: str  # CPU, CUDA, OPTIX, HIP, ONEAPI, METAL


@dataclass(frozen=True)
class SceneResult:
    scene: str
    samples_per_minute: float
    device_type: str
    device_names: tuple[str, ...]
    blender_version: str
    launcher: str
    script: str
    render_time_s: float | None


def parse_devices(text: str) -> list[Device]:
    """`devices` prints one `<name>\\t<type>` line per device."""
    out: list[Device] = []
    for line in text.splitlines():
        name, sep, kind = line.rpartition("\t")
        if sep and name.strip() and kind.strip():
            out.append(Device(name.strip(), kind.strip().upper()))
    return out


def best_gpu(devices: list[Device], preference: tuple[str, ...]) -> Device | None:
    for kind in preference:
        for device in devices:
            if device.type == kind:
                return device
    return None


def parse_benchmark(text: str) -> list[SceneResult]:
    """`benchmark --json` prints a JSON array, one object per scene."""
    start = text.find("[")
    if start < 0:
        raise ValueError("no JSON array in the launcher output")
    data = json.loads(text[start:])
    if not isinstance(data, list):
        raise ValueError("launcher JSON is not a list")
    return [_scene(item) for item in data]


def _scene(item: dict[str, Any]) -> SceneResult:
    stats = item["stats"]
    device = item.get("device_info") or {}
    names = tuple(str(d.get("name", "")) for d in device.get("compute_devices") or [])
    render = stats.get("render_time_no_sync")
    return SceneResult(
        scene=str(item["scene"]["label"]),
        samples_per_minute=float(stats["samples_per_minute"]),
        device_type=str(device.get("device_type", "")),
        device_names=names,
        blender_version=str(item["blender_version"]["version"]),
        launcher=str(item["benchmark_launcher"]["label"]),
        script=str(item["benchmark_script"]["label"]),
        render_time_s=float(render) if render is not None else None,
    )
