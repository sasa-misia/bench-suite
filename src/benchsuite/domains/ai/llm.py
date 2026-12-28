"""ai.llm: llama.cpp `llama-bench` prompt processing (pp512) and generation (tg128), CPU and GPU.

Models are per-level tools of the benchmark (Benchmark.level_tools): the runner downloads them
with the single confirmation of the run, so a standard run never downloads the 4.9 GB 8B model.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

import psutil

from benchsuite.core import proc
from benchsuite.core.context import Context
from benchsuite.core.i18n import T, Text
from benchsuite.core.model import BenchSkipped, Better, Finding, Metric, Outcome, Severity
from benchsuite.domains.ai.llama_parse import Device, TestResult, parse_bench, parse_devices
from benchsuite.domains.ai.tools import CPU_ID, GPU_ID, MODELS
from benchsuite.parameters.ai import (
    BENCH_TIMEOUT_S,
    CPU_LAYERS,
    GEN_TOKENS,
    GPU_LAYERS_ALL,
    GPU_SLOWER_PCT,
    LIST_TIMEOUT_S,
    MODEL_MEMORY_FACTOR,
    MODEL_MEMORY_MARGIN_MB,
    PROMPT_TOKENS,
    REPETITIONS,
)
from benchsuite.parameters.ai import MODELS as LEVEL_MODELS

AREA = "ai"
MB = 1e6
MIB = 1024**2
SHORT = {"llama-3.2-1b-q4km": "llama1b", "llama-3.1-8b-q4km": "llama8b"}


@dataclass(frozen=True)
class Run:
    backend: str  # "cpu" | "gpu"
    tests: list[TestResult]


def needed_mb(model_mb: float) -> float:
    return model_mb * MODEL_MEMORY_FACTOR + MODEL_MEMORY_MARGIN_MB


def _model_path(ctx: Context, model_id: str, notes: list[Text]) -> Path | None:
    """The installed model; the runner installed it or skipped this benchmark beforehand."""
    if ctx.tools.installed(model_id):
        return ctx.tools.path(model_id)
    notes.append(T("ai.llm.note.not_installed", model=MODELS[model_id].title))
    return None


def _bench(
    ctx: Context, exe: Path, model: Path, layers: int, extra: list[str], log_name: str
) -> list[TestResult]:
    result = proc.run(
        [
            exe,
            "-m",
            model,
            "-p",
            str(PROMPT_TOKENS),
            "-n",
            str(GEN_TOKENS),
            "-r",
            str(ctx.param(REPETITIONS)),
            "-ngl",
            str(layers),
            *extra,
            "-o",
            "json",
        ],
        timeout_s=BENCH_TIMEOUT_S,
        cwd=exe.parent,
        log_to=ctx.raw_dir / log_name,
    )
    return parse_bench(result.stdout)


def _gpu_devices(ctx: Context) -> list[Device]:
    exe = ctx.tools.path(GPU_ID)
    listing = proc.run(
        [exe, "--list-devices"],
        timeout_s=LIST_TIMEOUT_S,
        cwd=exe.parent,
        log_to=ctx.raw_dir / "list_devices.log",
    )
    return parse_devices(listing.stdout)


def _chosen(ctx: Context, devices: list[Device], notes: list[Text]) -> Device | None:
    """The GPU of this run among llama.cpp's devices (which include CPU libraries, such as
    Accelerate on macOS); without a choice, the first one."""
    if not devices:
        return None
    at = 0 if ctx.gpu is None else ctx.gpu.find([d.name for d in devices])
    if at is None:
        assert ctx.gpu is not None
        notes.append(T("gpus.not_seen", gpu=ctx.gpu.main.name))
        return None
    return devices[at]


def run(ctx: Context) -> Outcome:
    notes: list[Text] = []
    findings: list[Finding] = []
    metrics: list[Metric] = []
    runs_table: list[dict[str, object]] = []
    info: dict[str, object] = {
        "tests": f"pp{PROMPT_TOKENS}, tg{GEN_TOKENS}",
        "repetitions": ctx.param(REPETITIONS),
        "workload": workload(ctx.param(LEVEL_MODELS), ctx.param(REPETITIONS)),
    }
    threads = ctx.platform.worker_count
    devices = _gpu_devices(ctx)
    info["gpu_devices"] = [
        {"device": d.id, "name": d.name, "vram_total_mib": d.total_mib, "vram_free_mib": d.free_mib}
        for d in devices
    ]
    gpu = _chosen(ctx, devices, notes)
    available_mb = psutil.virtual_memory().available / MB
    for model_id in ctx.param(LEVEL_MODELS):
        spec = MODELS[model_id]
        need = needed_mb(spec.assets["any"].size_mb)
        if available_mb < need:
            notes.append(
                T("ai.llm.note.ram_short", model=spec.title, free_mb=available_mb, need_mb=need)
            )
            findings.append(_memory_finding(spec.title, "RAM", available_mb, need))
            info[f"{SHORT[model_id]}_no_memory"] = True  # read by the verdict per use
            continue
        model = _model_path(ctx, model_id, notes)
        if model is None:
            continue
        key = SHORT[model_id]
        runs: list[Run] = []
        if not ctx.gpu_only:
            ctx.progress(T("ai.llm.progress.cpu", model=spec.title, threads=threads))
            cpu = ["-t", str(threads)]
            log_name = f"{key}_cpu.json.log"
            exe = ctx.tools.path(CPU_ID)
            runs.append(Run("cpu", _bench(ctx, exe, model, CPU_LAYERS, cpu, log_name)))
        vram_mb = 0.0 if gpu is None else gpu.free_mib * MIB / MB
        if gpu is not None and vram_mb < need:
            findings.append(_memory_finding(spec.title, f"VRAM ({gpu.name})", vram_mb, need))
            notes.append(
                T("ai.llm.note.vram_short", model=spec.title, free_mb=vram_mb, need_mb=need)
            )
        elif gpu is not None:
            ctx.progress(T("ai.llm.progress.gpu", model=spec.title, gpu=gpu.name))
            info["gpu_tested"] = ctx.gpu.main.name if ctx.gpu else gpu.name
            runs.append(
                Run(
                    "gpu",
                    _bench(
                        ctx,
                        ctx.tools.path(GPU_ID),
                        model,
                        GPU_LAYERS_ALL,
                        ["-dev", gpu.id],
                        f"{key}_gpu.json.log",
                    ),
                )
            )
        for r in runs:
            metrics += _metrics(key, spec.title, r)
            first = r.tests[0]
            runs_table.append(
                {
                    "model": key,
                    "backend": r.backend,
                    "ggml_backends": first.backends,
                    "cpu_info": first.cpu_info,
                    "gpu_info": first.gpu_info or None,
                    "n_threads": first.n_threads,
                    "n_gpu_layers": first.n_gpu_layers,
                    "llama_build": first.build,
                }
            )
        findings += _gpu_slower(key, spec.title, metrics)
    if runs_table:
        info["llm_runs"] = runs_table
    if notes:
        info["not_run"] = notes
    if not metrics:
        raise BenchSkipped(_skip_reason(notes))
    if not devices:
        info["gpu"] = T("ai.llm.info.no_gpu")
    return Outcome(metrics=metrics, info=info, findings=findings)


def _skip_reason(notes: list[Text]) -> Text:
    """The first reason, and how many more (all of them are in info["not_run"] when it runs)."""
    if not notes:
        return T("ai.llm.skip.no_model")
    if len(notes) == 1:
        return T("ai.llm.skip.not_run", reason=notes[0])
    return T("ai.llm.skip.not_run_more", reason=notes[0], more=len(notes) - 1)


def _metrics(key: str, title: Text, r: Run) -> list[Metric]:
    label = "CPU" if r.backend == "cpu" else "GPU"
    out: list[Metric] = []
    for test in r.tests:
        params = {"model": title, "test": test.test, "device": label}
        out.append(
            Metric.of(
                f"{key}_{r.backend}_{test.test}",
                T("ai.llm.metric.prompt", **params)
                if test.test.startswith("pp")
                else T("ai.llm.metric.generation", **params),
                "tok/s",
                Better.HIGHER,
                test.samples_ts,
                note=test.backends,
            )
        )
    return out


def _gpu_slower(key: str, title: Text, metrics: list[Metric]) -> list[Finding]:
    by_key = {m.key: m for m in metrics}
    out: list[Finding] = []
    for test in (f"pp{PROMPT_TOKENS}", f"tg{GEN_TOKENS}"):
        cpu = by_key.get(f"{key}_cpu_{test}")
        gpu = by_key.get(f"{key}_gpu_{test}")
        if cpu is None or gpu is None or cpu.value <= 0:
            continue
        delta = (gpu.value - cpu.value) / cpu.value * 100
        if delta < -GPU_SLOWER_PCT:
            out.append(
                Finding(
                    f"ai.gpu_slower_{key}_{test}",
                    Severity.INFO,
                    AREA,
                    T("ai.llm.finding.gpu_slower.message", model=title, test=test, delta=delta),
                    evidence=T("ai.llm.finding.gpu_slower.evidence", cpu=cpu.value, gpu=gpu.value),
                    recommendation=T("ai.llm.finding.gpu_slower.recommendation"),
                    source=T("ai.llm.finding.gpu_slower.source", threshold=GPU_SLOWER_PCT),
                )
            )
    return out


def _memory_finding(title: Text, memory: str, free_mb: float, need_mb: float) -> Finding:
    return Finding(
        "ai.model_does_not_fit",
        Severity.INFO,
        AREA,
        T("ai.llm.finding.model_does_not_fit.message", model=title, memory=memory),
        evidence=T("ai.llm.finding.model_does_not_fit.evidence", free_mb=free_mb, need_mb=need_mb),
        recommendation=T("ai.llm.finding.model_does_not_fit.recommendation"),
        source=T("ai.llm.finding.model_does_not_fit.source"),
    )


def workload(models: tuple[str, ...], repetitions: int) -> dict[str, object]:
    """The parameters that define what the metric keys measure (compared by `bench compare`)."""
    return {
        "prompt_tokens": PROMPT_TOKENS,
        "gen_tokens": GEN_TOKENS,
        "repetitions": repetitions,
        "models": ", ".join(models),
        "cpu_layers": CPU_LAYERS,
        "gpu_layers": GPU_LAYERS_ALL,
    }
