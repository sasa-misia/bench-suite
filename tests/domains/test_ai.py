"""Domain `ai`: llama-bench parsing, memory estimate, GPU-slower finding."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from benchsuite.core.model import Better, Metric
from benchsuite.core.registry import load
from benchsuite.domains.ai import llm
from benchsuite.domains.ai.llama_parse import parse_bench, parse_devices
from benchsuite.parameters.ai import MODEL_MEMORY_FACTOR, MODEL_MEMORY_MARGIN_MB

SAMPLES = Path(__file__).parent / "samples"


def _read(name: str) -> str:
    return (SAMPLES / name).read_text(encoding="utf-8")


def test_list_devices_vulkan_sample() -> None:
    (dev,) = parse_devices(_read("llama_list_devices_vulkan.txt"))
    assert dev.id == "Vulkan0"
    assert dev.name == "Intel(R) Iris(R) Xe Graphics"
    assert (dev.total_mib, dev.free_mib) == (8054, 7395)


def test_list_devices_none() -> None:
    assert parse_devices("Available devices:\n  (none)\n") == []


def test_bench_cpu_sample() -> None:
    tests = parse_bench(_read("llama_bench_1b_cpu.json"))
    assert [t.test for t in tests] == ["pp512", "tg128"]
    for t in tests:
        assert len(t.samples_ts) == 5
        assert all(v > 0 for v in t.samples_ts)
        assert t.n_gpu_layers == 0
        assert "CPU" in t.backends
    assert tests[0].samples_ts[0] > tests[1].samples_ts[0]  # prompt faster than generation


def test_bench_gpu_sample() -> None:
    tests = parse_bench(_read("llama_bench_1b_vulkan.json"))
    assert [t.test for t in tests] == ["pp512", "tg128"]
    assert "Vulkan" in tests[0].backends
    assert tests[0].n_gpu_layers == 99


def test_bench_missing_threads_is_a_parser_error_not_zero() -> None:
    item = json.loads(_read("llama_bench_1b_cpu.json"))[0]
    del item["n_threads"]
    with pytest.raises(ValueError, match="entry 0: missing field 'n_threads'"):
        parse_bench(json.dumps([item]))


def test_workload_is_flat() -> None:
    load = llm.workload(("llama-3.2-1b-q4km",), 5)
    assert load["prompt_tokens"] == 512 and load["gen_tokens"] == 128
    assert all(isinstance(v, str | int | float) for v in load.values())


def test_bench_without_json_raises() -> None:
    with pytest.raises(ValueError, match="no JSON"):
        parse_bench("error: failed to load model")


def test_needed_memory() -> None:
    assert llm.needed_mb(1000.0) == pytest.approx(
        1000.0 * MODEL_MEMORY_FACTOR + MODEL_MEMORY_MARGIN_MB
    )


def _metric(key: str, value: float) -> Metric:
    return Metric.of(key, key, "tok/s", Better.HIGHER, [value, value, value])


def test_gpu_slower_finding() -> None:
    metrics = [
        _metric("llama1b_cpu_pp512", 100.0),
        _metric("llama1b_gpu_pp512", 300.0),
        _metric("llama1b_cpu_tg128", 30.0),
        _metric("llama1b_gpu_tg128", 20.0),
    ]
    findings = llm._gpu_slower("llama1b", "1B", metrics)
    assert [f.id for f in findings] == ["ai.gpu_slower_llama1b_tg128"]


def test_domain_registered() -> None:
    reg = load()
    bench = next(b for b in reg.benchmarks if b.id == "ai.llm")
    assert "llama-3.1-8b-q4km" not in bench.tools  # never downloaded implicitly
    for tool in ("llamacpp-cpu", "llamacpp-gpu", "llama-3.2-1b-q4km", "llama-3.1-8b-q4km"):
        assert all(len(a.sha256) == 64 for a in reg.tools[tool].assets.values())
