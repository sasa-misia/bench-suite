"""Parsing of llama.cpp `llama-bench` output: `--list-devices` text and `-o json` results."""

from __future__ import annotations

import json
import re
from dataclasses import dataclass
from typing import Any

_DEVICE = re.compile(
    r"^\s+(?P<id>[^\s:]+): (?P<name>.*) \((?P<total>\d+) MiB, (?P<free>\d+) MiB free\)"
)


@dataclass(frozen=True)
class Device:
    id: str  # e.g. "Vulkan0"
    name: str
    total_mib: int
    free_mib: int


def parse_devices(text: str) -> list[Device]:
    """Lines after "Available devices:"; "(none)" means only the CPU backend is loaded."""
    out: list[Device] = []
    for line in text.splitlines():
        match = _DEVICE.match(line)
        if match:
            out.append(
                Device(match["id"], match["name"].strip(), int(match["total"]), int(match["free"]))
            )
    return out


@dataclass(frozen=True)
class TestResult:
    test: str  # "pp512" or "tg128"
    samples_ts: tuple[float, ...]  # tokens/s of every repetition
    backends: str
    gpu_info: str
    cpu_info: str
    model_type: str
    n_threads: int
    n_gpu_layers: int
    build: str


def parse_bench(text: str) -> list[TestResult]:
    """`-o json` prints one JSON array; each object is one test (pp or tg) with its samples."""
    start = text.find("[")
    if start < 0:
        raise ValueError("no JSON array in llama-bench output")
    data = json.loads(text[start:])
    if not isinstance(data, list):
        raise ValueError("llama-bench JSON is not a list")
    return [_checked(index, item) for index, item in enumerate(data)]


def _checked(index: int, item: Any) -> TestResult:
    """A missing or malformed field is a parser error naming the entry, never a default."""
    if not isinstance(item, dict):
        raise ValueError(f"llama-bench JSON entry {index} is not an object: {item!r}")
    try:
        return _test(item)
    except KeyError as exc:
        raise ValueError(f"llama-bench JSON entry {index}: missing field {exc}") from exc
    except (TypeError, ValueError) as exc:
        raise ValueError(f"llama-bench JSON entry {index}: invalid value ({exc})") from exc


def _test(item: dict[str, Any]) -> TestResult:
    n_prompt = int(item["n_prompt"])
    n_gen = int(item["n_gen"])
    if n_prompt > 0 and n_gen == 0:
        test = f"pp{n_prompt}"
    elif n_gen > 0 and n_prompt == 0:
        test = f"tg{n_gen}"
    else:
        test = f"pp{n_prompt}+tg{n_gen}"
    samples = tuple(float(v) for v in item.get("samples_ts") or ())
    if not samples:
        raise ValueError(f"llama-bench test {test} has no samples_ts")
    return TestResult(
        test=test,
        samples_ts=samples,
        backends=str(item.get("backends", "")),
        gpu_info=str(item.get("gpu_info", "")),
        cpu_info=str(item.get("cpu_info", "")),
        model_type=str(item.get("model_type", "")),
        n_threads=int(item["n_threads"]),
        n_gpu_layers=int(item["n_gpu_layers"]),
        build=f"{item.get('build_number', '')} ({item.get('build_commit', '')})",
    )
