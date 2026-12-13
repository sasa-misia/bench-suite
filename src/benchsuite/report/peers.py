"""Which runs a report compares with: the chosen reference and the latest run of the other PCs.

The reference is saved per level in `.bench/config.json` (`bench config reference <run>`): quick
and standard runs measure different workloads. The first full run of a level becomes its
reference by itself, and the user is told; nothing replaces it silently.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from benchsuite.core import config, results
from benchsuite.core.model import UsageError
from benchsuite.core.paths import BenchPaths
from benchsuite.core.registry import DomainKind, Registry
from benchsuite.core.results import RunRecord
from benchsuite.parameters.report import DASHBOARD_MAX_PCS

SETTING = "reference"


@dataclass(frozen=True)
class Peers:
    reference: RunRecord | None
    missing: str = ""  # the saved reference, when its folder is gone or unreadable
    others: tuple[RunRecord, ...] = ()  # latest run of each other PC, same level


def saved(paths: BenchPaths, level: str) -> str | None:
    value = config.read(paths.config).get(SETTING) or {}
    name = value.get(level)
    return str(name) if name else None


def save(paths: BenchPaths, level: str, run: RunRecord | None) -> None:
    levels = dict(config.read(paths.config).get(SETTING) or {})
    levels.pop(level, None)
    if run is not None:
        levels[level] = run.path.relative_to(paths.results).as_posix()
    config.write(paths.config, SETTING, levels)


def measures_performance(record: RunRecord, reg: Registry) -> bool:
    kinds = {d.id: d.kind for d in reg.domains}
    return any(r.metrics and kinds.get(r.domain) is DomainKind.PERFORMANCE for r in record.results)


def find(record: RunRecord, paths: BenchPaths, reg: Registry) -> Peers:
    name = saved(paths, record.meta.level)
    reference, missing = None, ""
    if name:
        try:
            reference = results.load(paths.results / name)
        except (OSError, ValueError, KeyError, UsageError):
            missing = name
    return Peers(reference, missing, _others(record, paths, reg) if reference else ())


def _others(record: RunRecord, paths: BenchPaths, reg: Registry) -> tuple[RunRecord, ...]:
    """The latest performance run of the same level of every other PC, most recent first."""
    found: dict[str, RunRecord] = {}
    for folder in reversed(results.list_runs(paths)):
        host = folder.parent.name
        if host == record.path.parent.name or host in found or not _is_level(folder, record):
            continue
        try:
            other = results.load(folder)
        except (OSError, ValueError, KeyError, UsageError):
            continue  # `bench runs` lists the unreadable ones with the reason
        if measures_performance(other, reg):
            found[host] = other
        if len(found) == DASHBOARD_MAX_PCS - 1:
            break
    return tuple(found.values())


def _is_level(folder: Path, record: RunRecord) -> bool:
    """From the folder name (<date>_<time>_<level>[_label]), to avoid loading every run."""
    return record.meta.level in folder.name.split("_")[2:3]
