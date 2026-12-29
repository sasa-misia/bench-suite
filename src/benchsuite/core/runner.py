"""Runs a selection of benchmarks: plan, downloads, quiet-machine wait, isolation, records.

Everything the terminal shows also goes to the run's `logs/run.log` (in English, with
timestamps), together with what only matters for debugging: measured conditions, commands run
by `core.proc`, downloads, tracebacks of failed benchmarks.
"""

from __future__ import annotations

import logging
import os
import time
import traceback
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from dataclasses import asdict, dataclass, replace
from datetime import datetime
from pathlib import Path
from typing import Any

from benchsuite import __version__
from benchsuite.core import awake, conditions, control, other_gpus, scheduling
from benchsuite.core.context import Context, Options
from benchsuite.core.fetch import FetchError, ToolStore
from benchsuite.core.files import remove_tree
from benchsuite.core.gpus import GpuChoice
from benchsuite.core.i18n import FALLBACK, Lines, T, Text, UserText, render
from benchsuite.core.model import (
    Benchmark,
    BenchResult,
    BenchSkipped,
    BenchUnsupported,
    Level,
    Status,
)
from benchsuite.core.paths import BenchPaths
from benchsuite.core.platform import PlatformInfo
from benchsuite.core.registry import Registry
from benchsuite.core.results import (
    RunMeta,
    RunRecord,
    append_index,
    new_run_dir,
    pc_folder,
    save,
)
from benchsuite.parameters.core import (
    AUTO_DOWNLOAD_MAX_MB,
    QUIET_MAX_WAIT_S,
    RESULT_SCHEMA,
    RUN_NAME_MODULES,
)

ProgressFn = Callable[[UserText], None]
ConfirmFn = Callable[[UserText], bool]
EventFn = Callable[..., None]  # (kind, **plain data): progress for a program, not a person
INVENTORY_ID = "system.inventory"
LOG_ROOT = "bench"  # every module logs under this name; the run attaches its file to it


@dataclass(frozen=True)
class Plan:
    runnable: tuple[Benchmark, ...]
    not_here: tuple[tuple[Benchmark, UserText], ...]  # benchmark, reason (platform, opt-in)
    scope: UserText  # what was asked, in the name of the run folder: everything, modules, tests


def _scope(domains: tuple[str, ...], only: tuple[str, ...], exclude: tuple[str, ...]) -> UserText:
    """The choice in a few words. A single test is named; several are counted."""
    if only:
        return only[0] if len(only) == 1 else T("results.scope.tests", count=len(only))
    if domains:
        return (
            "-".join(domains)
            if len(domains) <= RUN_NAME_MODULES
            else T("results.scope.modules", count=len(domains))
        )
    return T("results.scope.partial") if exclude else T("results.scope.full")


def plan(
    registry: Registry,
    level: Level,
    platform: PlatformInfo,
    options: Options,
    domains: tuple[str, ...] = (),
    only: tuple[str, ...] = (),
    exclude: tuple[str, ...] = (),
) -> Plan:
    chosen = registry.select(level, domains, only, exclude)
    if INVENTORY_ID not in exclude and all(b.id != INVENTORY_ID for b in chosen):
        chosen = [b for b in registry.benchmarks if b.id == INVENTORY_ID] + chosen
    runnable: list[Benchmark] = []
    not_here: list[tuple[Benchmark, UserText]] = []
    for bench in chosen:
        if platform.os not in bench.platforms:
            not_here.append((bench, T("runner.not_on_platform", os=platform.os)))
        elif bench.opt_in and not options.enabled(bench.opt_in):
            if bench.id in only:
                flag = "--" + bench.opt_in.replace("_", "-")
                not_here.append((bench, T("runner.needs_option", option=flag)))
        else:
            runnable.append(bench)
    return Plan(tuple(runnable), tuple(not_here), _scope(domains, only, exclude))


def _result(
    bench: Benchmark,
    status: Status,
    reason: UserText,
    started: str = "",
    duration: float = 0.0,
    cond: dict[str, object] | None = None,
) -> BenchResult:
    return BenchResult(
        bench.id, bench.domain, status, reason, (), {}, (), started, duration, cond or {}
    )


def _reason(exc: BaseException) -> UserText:
    """BenchSkipped/BenchUnsupported carry a Text (or a plain string) as their message."""
    first = exc.args[0] if exc.args else ""
    return first if isinstance(first, Text) else str(exc)


class Runner:
    def __init__(
        self,
        registry: Registry,
        paths: BenchPaths,
        platform: PlatformInfo,
        options: Options,
        level: Level,
        label: str,
        progress: ProgressFn,
        confirm: ConfirmFn,
        event: EventFn = lambda _kind, **_data: None,
        gpu: GpuChoice | None = None,
    ):
        self.registry = registry
        self.paths = paths
        self.platform = platform
        self.options = options
        self.gpu = gpu
        self.level = level
        self.label = label
        self._progress = progress
        self.confirm = confirm
        self.event = event
        self.tools = ToolStore(paths, registry.tools, platform.key)
        self.self_download_approved: set[str] = set()
        self.self_download_declined: dict[str, UserText] = {}
        self.log = logging.getLogger(f"{LOG_ROOT}.runner")

    def say(self, text: UserText, level: int = logging.INFO) -> None:
        """Show a message in the terminal and write it to the run log."""
        self._progress(text)
        self.log.log(level, "%s", render(text, FALLBACK))

    def prepare_tools(self, benches: tuple[Benchmark, ...]) -> dict[str, UserText]:
        """Download what the selection needs, after one confirmation for everything above the
        automatic threshold (tools, models, and downloads benchmarks perform themselves).

        Returns {tool_id: reason} for unavailable tools; benchmarks whose own downloads were
        not approved are in `self.self_download_declined`.
        """
        os_name = self.platform.os
        needed = {
            t
            for b in benches
            for t in b.tools_for(self.level, os_name)
            if self.tools.available_here(t)
        }
        pending = self.tools.pending(needed)
        own = {
            b.id: (b, mb)
            for b in benches
            if b.self_download_mb is not None
            and (mb := b.self_download_mb(self.paths, self.level)) > 0
        }
        self.self_download_approved = {b.id for b in benches if b.self_download_mb} - set(own)
        if not pending and not own:
            return {}
        total = sum(p.asset.size_mb for p in pending) + sum(mb for _, mb in own.values())
        lines: list[UserText] = []
        lines += [
            T(
                "runner.download_line",
                tool=p.tool.title,
                version=p.tool.version,
                mb=p.asset.size_mb,
                license=p.tool.license,
                homepage=p.tool.homepage,
            )
            for p in pending
        ] + [T("runner.self_download_line", bench=b.title, mb=mb) for b, mb in own.values()]
        if self.options.offline:
            reason: UserText = T("runner.offline_no_download")
            self.self_download_declined = dict.fromkeys(own, reason)
            return {p.tool.id: reason for p in pending}
        for line in lines:
            self.log.info("download needed: %s", render(line, FALLBACK))
        accepted = (
            total <= AUTO_DOWNLOAD_MAX_MB
            or self.options.yes
            or self.confirm(
                T(
                    "runner.confirm_downloads",
                    total=total,
                    folder=str(self.paths.root),
                    lines=Lines(tuple(lines)),
                )
            )
        )
        if not accepted:
            reason = T("runner.download_declined")
            self.log.info("downloads declined")
            self.self_download_declined = dict.fromkeys(own, reason)
            return {p.tool.id: reason for p in pending}
        self.self_download_approved |= set(own)
        unavailable: dict[str, UserText] = {}
        for p in pending:
            try:
                self.tools.install(p.tool.id, self.say)
            except (FetchError, OSError) as exc:
                unavailable[p.tool.id] = T("runner.download_failed", error=str(exc))
                self.say(T("runner.error", error=str(exc)), logging.ERROR)
        return unavailable

    def run(self, the_plan: Plan, preflight: dict[str, Any] | None = None) -> RunRecord:
        now = datetime.now().astimezone()
        folder = pc_folder(self.platform.hostname, self.platform.machine_id)
        run_dir = new_run_dir(
            self.paths, folder, self.level.value, render(the_plan.scope), self.label, now
        )
        with run_log(run_dir / "logs" / "run.log"), awake.keep() as held:
            if self.platform.machine_id is None:
                self.say(T("runner.no_machine_id", folder=folder), logging.WARNING)
            if not held:
                self.say(T("runner.not_kept_awake"), logging.WARNING)
            elif self.platform.os == "linux":  # the desktop decides about the screen
                self.say(T("runner.kept_awake_no_screen"))
            else:
                self.say(T("runner.kept_awake"))
            asking = [b.title for b in the_plan.runnable if b.asks_admin]
            if asking and not self.platform.is_admin and self.platform.os == "windows":
                self.say(T("runner.admin_prompt_ahead", benches=asking), logging.WARNING)
            return self._run(the_plan, run_dir, now, preflight or {})

    def _run(
        self, the_plan: Plan, run_dir: Path, now: datetime, preflight: dict[str, Any]
    ) -> RunRecord:
        meta = RunMeta(
            schema=RESULT_SCHEMA,
            tool_version=__version__,
            run_id=run_dir.name,
            label=self.label,
            level=self.level.value,
            host=self.platform.hostname,
            started_at=now.isoformat(timespec="seconds"),
            finished_at="",
            platform=asdict(self.platform),
            options=asdict(self.options),
            selection=tuple(b.id for b in the_plan.runnable),
            complete=False,
            preflight=preflight,
        )
        self.log.info("preflight %s", preflight)
        self.log.info(
            "bench-suite %s, level %s, platform %s",
            __version__,
            self.level.value,
            asdict(self.platform),
        )
        self.log.info("options %s", asdict(self.options))
        record = RunRecord(
            meta,
            tuple(_result(b, Status.UNSUPPORTED, why) for b, why in the_plan.not_here),
            run_dir,
        )
        for b, why in the_plan.not_here:
            self.log.info("%s not run here: %s", b.id, render(why, FALLBACK))
        save(record)
        self.say(T("runner.results_in", folder=str(run_dir)))
        # Before the first control measure, so that all of them are taken in the same state.
        scheduling.adopt(os.getpid(), "bench-suite")
        tests = [{"id": b.id, "title": render(b.title)} for b in the_plan.runnable]
        self.event("plan", folder=str(run_dir), tests=tests)
        unavailable = self.prepare_tools(the_plan.runnable)
        total = len(the_plan.runnable)
        start = time.monotonic()
        try:
            for i, bench in enumerate(the_plan.runnable, 1):
                remaining = self._eta_minutes(the_plan.runnable[i - 1 :])
                elapsed = (time.monotonic() - start) / 60
                self.say(
                    T(
                        "runner.bench_start",
                        i=i,
                        total=total,
                        id=bench.id,
                        title=bench.title,
                        elapsed=elapsed,
                    )
                    if remaining is None
                    else T(
                        "runner.bench_start_eta",
                        i=i,
                        total=total,
                        id=bench.id,
                        title=bench.title,
                        elapsed=elapsed,
                        remaining=remaining,
                    )
                )
                self.event("test_start", id=bench.id, i=i, total=total, remaining_min=remaining)
                result = self._run_one(bench, run_dir, unavailable)
                self.event(
                    "test_done",
                    id=bench.id,
                    status=result.status.value,
                    reason=render(result.reason),
                    seconds=round(result.duration_s, 1),
                )
                self.say(
                    T(
                        "runner.bench_done",
                        status=T(f"status.{result.status.value}"),
                        seconds=result.duration_s,
                    )
                    if not result.reason
                    else T(
                        "runner.bench_done_reason",
                        status=T(f"status.{result.status.value}"),
                        reason=result.reason,
                        seconds=result.duration_s,
                    ),
                    logging.ERROR if result.status == Status.FAILED else logging.INFO,
                )
                record = replace(record, results=(*record.results, result))
                save(record)
        except KeyboardInterrupt:
            self.say(T("runner.interrupted"), logging.WARNING)
            record = replace(record, meta=replace(record.meta, finished_at=_now()))
            save(record)
            append_index(self.paths, record)
            raise
        raw = run_dir / "raw"
        if raw.is_dir() and not any(raw.iterdir()):
            raw.rmdir()
        record = replace(record, meta=replace(record.meta, finished_at=_now(), complete=True))
        save(record)
        append_index(self.paths, record)
        self.log.info("run complete in %.1f min", (time.monotonic() - start) / 60)
        return record

    def _with_standby(self, result: BenchResult, seconds: float | None) -> BenchResult:
        seconds = None if seconds is None else round(seconds, 1)
        self.log.info("%s standby %s s", result.bench_id, seconds)
        if seconds is None:
            self.say(T("runner.standby_unknown"), logging.WARNING)
        elif seconds:
            self.say(T("runner.was_in_standby", seconds=seconds), logging.WARNING)
        return replace(result, conditions={**result.conditions, "standby_s": seconds})

    def _eta_minutes(self, benches: tuple[Benchmark, ...]) -> float | None:
        """Remaining minutes from the benchmarks' own estimates; None if any has none."""
        estimates = [b.est_minutes.get(self.level.value) for b in benches]
        if any(e is None for e in estimates):
            return None
        return sum(e for e in estimates if e is not None)

    def _run_one(
        self, bench: Benchmark, run_dir: Path, unavailable: dict[str, UserText]
    ) -> BenchResult:
        tools = bench.tools_for(self.level, self.platform.os)
        missing: list[UserText] = [
            T("runner.tool_problem", tool=t, problem=unavailable[t])
            for t in tools
            if t in unavailable
        ]
        missing += [
            T("runner.tool_not_for_platform", tool=t, platform=self.platform.key)
            for t in tools
            if not self.tools.available_here(t)
        ]
        if bench.id in self.self_download_declined:
            missing.append(self.self_download_declined[bench.id])
        if missing:
            return _result(bench, Status.SKIPPED, T("runner.missing", items=missing))
        usage, waited = conditions.wait_quiet(QUIET_MAX_WAIT_S[self.level.value])
        cond = conditions.snapshot(usage, waited) | control.measure(self.platform.logical_cpus)
        self.log.info("%s conditions %s", bench.id, cond)
        if not cond["quiet"]:
            self.say(T("runner.busy_machine", cpu=usage), logging.WARNING)
        if cond["on_battery"]:
            self.say(T("runner.on_battery"), logging.WARNING)
        before = awake.mark()
        with scheduling.recorded() as given:
            result = self._measure(bench, run_dir, cond)
        self.log.info("%s scheduling %s", bench.id, given)
        cond = {**result.conditions, "scheduling": scheduling.as_dicts(given)}
        return self._with_standby(replace(result, conditions=cond), awake.standby_since(before))

    def _measure(self, bench: Benchmark, run_dir: Path, cond: dict[str, Any]) -> BenchResult:
        started = _now()
        work_dir = self.paths.work / bench.id
        remove_tree(work_dir)
        work_dir.mkdir(parents=True)
        raw_dir = run_dir / "raw" / bench.id
        raw_dir.mkdir(parents=True, exist_ok=True)
        bench_log = logging.getLogger(f"{LOG_ROOT}.bench.{bench.id}")

        def progress(message: UserText) -> None:
            self._progress(T("runner.bench_progress", message=message))
            bench_log.info("%s", render(message, FALLBACK))

        ctx = Context(
            level=self.level,
            options=self.options,
            platform=self.platform,
            paths=self.paths,
            tools=self.tools,
            work_dir=work_dir,
            raw_dir=raw_dir,
            downloads_approved=bench.id in self.self_download_approved,
            log=bench_log,
            progress=progress,
            gpu=self.gpu if bench.per_gpu else None,
        )
        t0 = time.perf_counter()
        try:
            outcome = bench.run(ctx)
            if bench.per_gpu and other_gpus.wants_all(self.options.gpu):
                outcome = other_gpus.add_to(outcome, bench, ctx)
        except BenchSkipped as exc:
            return _result(
                bench, Status.SKIPPED, _reason(exc), started, time.perf_counter() - t0, cond
            )
        except BenchUnsupported as exc:
            return _result(
                bench, Status.UNSUPPORTED, _reason(exc), started, time.perf_counter() - t0, cond
            )
        except Exception as exc:  # a failing benchmark must not stop the run; it is recorded
            bench_log.error("failed:\n%s", traceback.format_exc())
            return _result(
                bench,
                Status.FAILED,
                f"{type(exc).__name__}: {exc}",
                started,
                time.perf_counter() - t0,
                cond,
            )
        finally:
            self._tidy(work_dir, raw_dir)
        duration = time.perf_counter() - t0
        for m in outcome.metrics:
            bench_log.info(
                "metric %s = %s %s (n=%d, cv=%s%%)",
                m.key,
                m.value,
                m.unit,
                m.summary.n,
                m.summary.cv_pct,
            )
        for f in outcome.findings:
            bench_log.info(
                "finding %s [%s]: %s", f.id, f.severity.value, render(f.message, FALLBACK)
            )
        return BenchResult(
            bench.id,
            bench.domain,
            Status.OK,
            "",
            tuple(outcome.metrics),
            self._with_gpus(bench, outcome.info),
            tuple(outcome.findings),
            started,
            duration,
            cond,
        )

    def _with_gpus(self, bench: Benchmark, info: dict[str, Any]) -> dict[str, Any]:
        """Every GPU of the PC next to the one tested: the report says which were left out."""
        if not bench.per_gpu or self.gpu is None:
            return info
        return {**info, "gpus_present": [g.name for g in self.gpu.present]}

    def _tidy(self, work_dir: Path, raw_dir: Path) -> None:
        """Remove a benchmark's temporary files, and its evidence folder when it is empty."""
        if not any(raw_dir.iterdir()):
            raw_dir.rmdir()
        try:
            remove_tree(work_dir)
            if self.paths.temp_folder is not None:
                remove_tree(self.paths.staged_tools)
        except OSError as exc:  # the result stands; the leftover is reported, not hidden
            self.log.warning("cannot remove temporary files: %s", exc)
            self.say(T("runner.work_dir_left", folder=str(work_dir)), logging.WARNING)


def _now() -> str:
    return datetime.now().astimezone().isoformat(timespec="seconds")


@contextmanager
def run_log(path: Path) -> Iterator[None]:
    """Attach a file handler to the `bench` logger tree for the duration of a run."""
    path.parent.mkdir(parents=True, exist_ok=True)
    root = logging.getLogger(LOG_ROOT)
    root.setLevel(logging.DEBUG)
    root.propagate = False
    handler = logging.FileHandler(path, encoding="utf-8")
    handler.setFormatter(logging.Formatter("%(asctime)s %(levelname)-7s %(name)s: %(message)s"))
    root.addHandler(handler)
    try:
        yield
    finally:
        root.removeHandler(handler)
        handler.close()
