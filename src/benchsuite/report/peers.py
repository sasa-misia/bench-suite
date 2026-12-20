"""Which runs a report compares with: the chosen reference and one run of each other PC.

The reference is saved per level in `.bench/config.json` (`bench config reference <run>`): quick
and standard runs measure different workloads. The first full run of a level becomes its
reference by itself, and the user is told; nothing replaces it silently.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

from benchsuite.core import config, results
from benchsuite.core.conditions import was_in_standby
from benchsuite.core.i18n import Text, render
from benchsuite.core.model import UsageError
from benchsuite.core.paths import BenchPaths
from benchsuite.core.registry import DomainKind, Registry
from benchsuite.core.results import RunRecord
from benchsuite.parameters.report import REPORT_OTHER_PCS

SETTING = "reference"


@dataclass(frozen=True)
class Peers:
    reference: RunRecord | None
    missing: str = ""  # the saved reference, when its folder is gone or unreadable
    others: tuple[RunRecord, ...] = ()  # one run of each other PC, same level
    unreadable: tuple[str, ...] = ()  # runs of other PCs that could not be read, with the reason
    left_out: int = 0  # other PCs past REPORT_OTHER_PCS, not shown


def saved(paths: BenchPaths, level: str) -> str | None:
    value = config.read(paths.config).get(SETTING) or {}
    name = value.get(level)
    return str(name) if name else None


def save(paths: BenchPaths, level: str, run: RunRecord | None) -> None:
    levels = dict(config.read(paths.config).get(SETTING) or {})
    levels.pop(level, None)
    if run is not None:
        levels[level] = run.path.resolve().relative_to(paths.results.resolve()).as_posix()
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
        except (OSError, UsageError):
            missing = name
    if reference is None:
        return Peers(None, missing)
    others, unreadable = _others(record, paths, reg, reference)
    shown = others[:REPORT_OTHER_PCS]
    return Peers(reference, missing, shown, unreadable, len(others) - len(shown))


def _others(
    record: RunRecord, paths: BenchPaths, reg: Registry, reference: RunRecord
) -> tuple[tuple[RunRecord, ...], tuple[str, ...]]:
    """One complete run of the same level for every other PC: the one with most tests in common
    with this run (a later `--only cpu` must not hide a full run), the latest among equals.
    The PC of a run is read from the run itself (`pc_key`), not from its folder. The PC of the
    reference is left out: the reports show it as the reference."""
    wanted = {r.bench_id for r in record.results if r.metrics}
    loaded: list[RunRecord] = []
    unreadable = []
    for folder in reversed(results.list_runs(paths)):
        if folder == record.path or not _is_level(folder, record):
            continue
        try:
            other = results.load(folder)
        except (OSError, UsageError) as exc:
            # Its PC cannot be read either: said for other folders; in this PC's own folder it
            # is most likely one of its own old runs, which the report does not need.
            if folder.parent != record.path.parent:
                # The folder once, relative to the results: full paths make a wall of text.
                where = f"{folder.parent.name}/{folder.name}"
                unreadable.append(error_text(exc).replace(str(folder), where))
            continue
        if other.meta.complete and measures_performance(other, reg):
            loaded.append(other)
    key = pc_key([record, reference, *loaded])
    best: dict[str, tuple[int, RunRecord]] = {}
    for other in loaded:
        pc = key(other)
        if pc in (key(record), key(reference)):
            continue
        common = sum(
            1
            for r in other.results
            if r.metrics and r.bench_id in wanted and not was_in_standby(r.conditions)
        )
        if pc not in best or common > best[pc][0]:
            best[pc] = (common, other)
    chosen = sorted((r for _, r in best.values()), key=lambda r: r.path.name, reverse=True)
    return tuple(chosen), tuple(unreadable)


def pc_key(runs: list[RunRecord]) -> Callable[[RunRecord], str]:
    """Which PC a run comes from: its machine id. Runs older than 0.2.3 have none; assumption:
    such a run is of the PC whose newer runs carry the same host name, exactly, case included
    ("salva" is not "Salva", though Windows put both in one folder), when that name belongs to
    one id only; otherwise its PC is its host name."""
    ids: dict[str, set[str]] = {}
    for run in runs:
        if machine_id(run):
            ids.setdefault(run.meta.host, set()).add(machine_id(run))

    def key(run: RunRecord) -> str:
        own = machine_id(run)
        if own:
            return f"id:{own}"
        known = ids.get(run.meta.host, set())
        return f"id:{next(iter(known))}" if len(known) == 1 else f"host:{run.meta.host}"

    return key


def machine_id(run: RunRecord) -> str:
    value = run.meta.platform.get("machine_id")
    return value if isinstance(value, str) else ""


def error_text(exc: Exception) -> str:
    text = exc.args[0] if exc.args else exc
    return render(text) if isinstance(text, Text) else str(text)


def _is_level(folder: Path, record: RunRecord) -> bool:
    """From the folder name (<date>_<time>_<level>[_label]), to avoid loading every run."""
    return record.meta.level in folder.name.split("_")[2:3]
