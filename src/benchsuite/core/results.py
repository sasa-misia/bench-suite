"""Run records: the `run.json` format (schema in docs/results-format.md), the run folder, the index.

`run.json` is rewritten after every benchmark, so a crash or Ctrl+C still leaves a valid record
of what finished.
"""

from __future__ import annotations

import dataclasses
import json
from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any

from benchsuite.core.i18n import T, from_json
from benchsuite.core.model import (
    BenchResult,
    Better,
    Finding,
    Metric,
    Severity,
    Status,
    UsageError,
)
from benchsuite.core.paths import BenchPaths, safe_name
from benchsuite.core.stats import Summary
from benchsuite.parameters.core import RESULT_SCHEMA

RUN_FILE = "run.json"


@dataclass(frozen=True)
class RunMeta:
    schema: str
    tool_version: str
    run_id: str
    label: str
    level: str
    host: str
    started_at: str
    finished_at: str
    platform: Mapping[str, Any]
    options: Mapping[str, Any]
    selection: tuple[str, ...]
    complete: bool  # False while running or when interrupted
    preflight: Mapping[str, Any] = field(default_factory=dict)  # machine state at start


@dataclass(frozen=True)
class RunRecord:
    meta: RunMeta
    results: tuple[BenchResult, ...]
    path: Path = field(compare=False)

    def result(self, bench_id: str) -> BenchResult | None:
        return next((r for r in self.results if r.bench_id == bench_id), None)

    @property
    def machine(self) -> Mapping[str, Any]:
        inventory = self.result("system.inventory")
        return inventory.info if inventory is not None else {}

    @property
    def findings(self) -> list[Finding]:
        return [f for r in self.results for f in r.findings]


def pc_folder(host: str, machine_id: str | None) -> str:
    """The folder of one PC's runs. The host name alone is not enough: two PCs may share it,
    and Windows ignores case ("salva" and "Salva" are one folder there). Without an id (the
    system did not give one, or a run older than 0.2.3) it is the host name alone."""
    return f"{safe_name(host)}-{machine_id}" if machine_id else safe_name(host)


def new_run_dir(paths: BenchPaths, folder: str, level: str, label: str, now: datetime) -> Path:
    name = f"{now:%Y-%m-%d_%H%M%S}_{level}"
    if label:
        name += f"_{safe_name(label)}"
    run_dir = paths.results / folder / name
    run_dir.mkdir(parents=True, exist_ok=False)
    return run_dir


def to_jsonable(obj: Any) -> Any:
    if dataclasses.is_dataclass(obj) and not isinstance(obj, type):
        return {f.name: to_jsonable(getattr(obj, f.name)) for f in dataclasses.fields(obj)}
    if isinstance(obj, Mapping):
        return {str(k): to_jsonable(v) for k, v in obj.items()}
    if isinstance(obj, list | tuple):
        return [to_jsonable(v) for v in obj]
    if isinstance(obj, Path):
        return str(obj)
    return obj


def save(record: RunRecord) -> None:
    data = {"meta": to_jsonable(record.meta), "results": to_jsonable(record.results)}
    tmp = record.path / (RUN_FILE + ".tmp")
    tmp.write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8")
    tmp.replace(record.path / RUN_FILE)


def append_index(paths: BenchPaths, record: RunRecord) -> None:
    line = {
        "run_id": record.meta.run_id,
        "path": str(record.path.relative_to(paths.results)),
        "host": record.meta.host,
        "label": record.meta.label,
        "level": record.meta.level,
        "started_at": record.meta.started_at,
        "complete": record.meta.complete,
        "benchmarks": {r.bench_id: r.status.value for r in record.results},
    }
    paths.results.mkdir(parents=True, exist_ok=True)
    with paths.index.open("a", encoding="utf-8") as fh:
        fh.write(json.dumps(line, ensure_ascii=False) + "\n")


def _summary(d: Mapping[str, Any]) -> Summary:
    return Summary(**d)


def _metric(d: Mapping[str, Any]) -> Metric:
    return Metric(
        key=d["key"],
        title=from_json(d["title"]),
        unit=d["unit"],
        better=Better(d["better"]),
        samples=tuple(d["samples"]),
        summary=_summary(d["summary"]),
        note=from_json(d.get("note", "")),
    )


TEXT_FIELDS = ("message", "evidence", "recommendation", "source")


def _finding(d: Mapping[str, Any]) -> Finding:
    texts = {k: from_json(d[k]) for k in TEXT_FIELDS if k in d}
    return Finding(**{**d, **texts, "severity": Severity(d["severity"])})


def rehydrate(obj: Any) -> Any:
    """Turn the stored form of translatable texts ({"key", "params"}) back into Text objects,
    anywhere inside `info`."""
    if isinstance(obj, dict):
        if set(obj) == {"key", "params"} and isinstance(obj["key"], str):
            return from_json(obj)
        return {k: rehydrate(v) for k, v in obj.items()}
    if isinstance(obj, list):
        return [rehydrate(v) for v in obj]
    return obj


def _result(d: Mapping[str, Any]) -> BenchResult:
    return BenchResult(
        bench_id=d["bench_id"],
        domain=d["domain"],
        status=Status(d["status"]),
        reason=from_json(d["reason"]),
        metrics=tuple(_metric(m) for m in d["metrics"]),
        info=rehydrate(d["info"]),
        findings=tuple(_finding(f) for f in d["findings"]),
        started_at=d["started_at"],
        duration_s=d["duration_s"],
        conditions=d["conditions"],
    )


def load(path: Path) -> RunRecord:
    """Load a run from its folder or its run.json. Whatever is wrong with the file is one kind of
    error, with the reason: a run may come from another PC and another version."""
    run_dir = path.parent if path.name == RUN_FILE else path
    file = run_dir / RUN_FILE
    if not file.is_file():
        raise UsageError(T("results.no_run_file", folder=str(run_dir)))
    try:
        return _record(json.loads(file.read_text(encoding="utf-8")), file)
    except (KeyError, TypeError, ValueError, AttributeError) as exc:
        error = f"{type(exc).__name__}: {exc}"
        raise UsageError(T("results.malformed", file=str(file), error=error)) from exc


def _record(data: Mapping[str, Any], file: Path) -> RunRecord:
    meta = data["meta"]
    major = str(meta["schema"]).split(".")[0]
    if major != RESULT_SCHEMA.split(".")[0]:
        raise UsageError(
            T(
                "results.schema_unreadable",
                file=str(file),
                schema=str(meta["schema"]),
                expected=RESULT_SCHEMA,
            )
        )
    return RunRecord(
        meta=RunMeta(**{**meta, "selection": tuple(meta["selection"])}),
        results=tuple(_result(r) for r in data["results"]),
        path=file.parent,
    )


def list_runs(paths: BenchPaths) -> list[Path]:
    """All run folders, oldest first (by folder name, which starts with the date)."""
    if not paths.results.is_dir():
        return []
    runs = [p.parent for p in paths.results.glob(f"*/*/{RUN_FILE}")]
    return sorted(runs, key=lambda p: p.name)


def resolve(paths: BenchPaths, ref: str) -> Path:
    """A run reference: a path, `latest`, `previous`, or `latest~N`."""
    candidate = Path(ref)
    if candidate.exists():
        return candidate
    runs = list_runs(paths)
    steps = {"latest": 0, "previous": 1}
    if ref in steps or ref.startswith("latest~"):
        back = steps.get(ref)
        if back is None:
            back = int(ref.split("~", 1)[1])
        if back >= len(runs):
            raise UsageError(
                T("results.not_enough_runs", count=len(runs), folder=str(paths.results), ref=ref)
            )
        return runs[-1 - back]
    matches = [r for r in runs if ref in r.name]
    if len(matches) == 1:
        return matches[0]
    raise UsageError(
        T("results.run_not_found", ref=ref, matches=len(matches), folder=str(paths.results))
    )
