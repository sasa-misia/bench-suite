"""`--gpu all`: repeats a GPU benchmark on the GPUs that are not the main one.

Their numbers are facts of the result (`info["other_gpus"]`, a table of the report), never
metrics: a score compares the main GPU of two PCs, not the average of all the GPUs.
"""

from __future__ import annotations

import traceback
from dataclasses import replace
from typing import Any

from benchsuite.core.context import Context
from benchsuite.core.i18n import T, Text
from benchsuite.core.model import (
    Benchmark,
    BenchSkipped,
    BenchUnsupported,
    Finding,
    Metric,
    Outcome,
)
from benchsuite.parameters.gpu import ALL_GPUS


def wants_all(option: str) -> bool:
    return option.strip().lower() == ALL_GPUS


def measure(bench: Benchmark, ctx: Context) -> tuple[list[dict[str, Any]], list[Finding]]:
    """One row per metric of each further GPU; a GPU that cannot run it has a row saying why.
    An error on one of them does not discard the result of the main GPU: it is logged and shown."""
    rows: list[dict[str, Any]] = []
    findings: list[Finding] = []
    for i, choice in enumerate(ctx.gpu.others if ctx.gpu else (), 2):
        name = choice.main.name
        ctx.progress(T("gpus.progress", gpu=name))
        extra = replace(ctx, gpu=choice, raw_dir=ctx.raw_dir / f"gpu{i}")
        try:
            outcome = bench.run(extra)
        except (BenchSkipped, BenchUnsupported) as exc:
            rows.append(_why_not(name, exc.args[0] if exc.args else ""))
            continue
        except Exception as exc:  # recorded like a failed benchmark, the run goes on
            ctx.log.error("failed on %s:\n%s", name, traceback.format_exc())
            rows.append(_why_not(name, f"{type(exc).__name__}: {exc}"))
            continue
        rows += [_row(name, m) for m in outcome.metrics]
        findings += [
            replace(f, message=T("gpus.finding", gpu=name, message=f.message))
            for f in outcome.findings
        ]
    return rows, findings


def add_to(outcome: Outcome, bench: Benchmark, ctx: Context) -> Outcome:
    rows, findings = measure(bench, ctx)
    if not rows and not findings:
        return outcome
    return replace(
        outcome,
        info={**outcome.info, "other_gpus": rows},
        findings=[*outcome.findings, *findings],
    )


def _row(gpu: str, m: Metric) -> dict[str, Any]:
    s = m.summary
    return {
        "gpu": gpu, "metric": m.title, "value": m.value, "unit": m.unit,
        "min": s.min, "max": s.max, "samples": s.n, "notes": None,
    }  # fmt: skip


def _why_not(gpu: str, reason: Text | str) -> dict[str, Any]:
    return {
        "gpu": gpu, "metric": None, "value": None, "unit": None,
        "min": None, "max": None, "samples": None, "notes": reason,
    }  # fmt: skip
