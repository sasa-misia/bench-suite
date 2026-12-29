"""Command line: `bench help | run | scan | list | devices | runs | compare | report | fetch |
clean | config`. Without a command it shows the quick guide.

The language is resolved first (`--lang`, BENCH_LANG, saved setting, system), then the parser is
built, so help texts are translated too.
"""

from __future__ import annotations

import argparse
import json
import sys
from collections.abc import Iterator, Sequence
from contextlib import contextmanager
from pathlib import Path

from benchsuite import __version__, app_data, cli_help, device_list
from benchsuite.cli_output import JsonLines, Output, Terminal
from benchsuite.core import (
    conditions,
    footprint,
    gpus,
    i18n,
    other_gpus,
    preflight,
    registry,
    results,
)
from benchsuite.core import platform as platform_mod
from benchsuite.core.context import Options
from benchsuite.core.fetch import ToolStore, asset_for
from benchsuite.core.i18n import T, UserText, render
from benchsuite.core.lock import RunLockedError, run_lock
from benchsuite.core.model import Level, Status, UsageError
from benchsuite.core.paths import BenchPaths
from benchsuite.core.runner import Runner, plan
from benchsuite.report import compare as compare_mod
from benchsuite.report import peers
from benchsuite.report import render as report_render

SETTINGS = ("lang", "reference")
LANG_CHOICES = (*i18n.SUPPORTED, i18n.AUTO)


class _Out:
    """Where this command talks to: the terminal, or the app with `--events`."""

    to: Output = Terminal()


def say(text: UserText) -> None:
    _Out.to.say(text)


def _csv(value: str) -> tuple[str, ...]:
    return tuple(v.strip() for v in value.split(",") if v.strip())


def _h(key: str) -> str:
    return render(T(f"cli.help.{key}"))


def _run_options(r: argparse.ArgumentParser) -> None:
    r.add_argument(
        "--level",
        choices=[lv.value for lv in Level],
        default=Level.STANDARD.value,
        help=_h("level"),
    )
    r.add_argument("--domains", type=_csv, default=(), help=_h("domains"))
    r.add_argument("--only", type=_csv, default=(), help=_h("only"))
    r.add_argument("--exclude", type=_csv, default=(), help=_h("exclude"))
    r.add_argument("--label", default="", help=_h("label"))
    r.add_argument("--drive", type=_csv, default=(), help=_h("drive"))
    r.add_argument("--gpu", default="", help=_h("gpu"))
    r.add_argument("--audio-device", default="", help=_h("audio_device"))
    r.add_argument("--audio-loopback", action="store_true", help=_h("audio_loopback"))
    r.add_argument("--game-process", default="", help=_h("game_process"))
    r.add_argument("--capture-seconds", type=float, default=0.0, help=_h("capture_seconds"))
    r.add_argument("--yes", action="store_true", help=_h("yes"))
    r.add_argument("--offline", action="store_true", help=_h("offline"))
    r.add_argument("--open", action="store_true", help=_h("open"))
    r.add_argument("--force", action="store_true", help=_h("force"))
    r.add_argument("--temp-dir", default="", metavar="DIR", help=_h("temp_dir"))

    r.add_argument("--events", action="store_true", help=_h("events"))


def _parser() -> argparse.ArgumentParser:
    modules = ", ".join(d.id for d in registry.load().domains)
    p = argparse.ArgumentParser(
        prog="bench",
        description=_h("description"),
        epilog=render(T("cli.help.epilog", modules=modules, cmd=cli_help.launcher())),
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    p.add_argument("--version", action="version", version=f"bench-suite {__version__}")
    p.add_argument("--lang", choices=LANG_CHOICES, help=_h("lang"))
    # --lang is accepted before or after the command (`bench report latest --lang en`).
    common = argparse.ArgumentParser(add_help=False)
    common.add_argument("--lang", choices=LANG_CHOICES, default=argparse.SUPPRESS, help=_h("lang"))
    sub = p.add_subparsers(dest="command")
    levels = [lv.value for lv in Level]

    r = sub.add_parser("run", parents=[common], help=_h("run"))
    _run_options(r)

    sc = sub.add_parser("scan", parents=[common], help=_h("scan"))
    sc.add_argument("--label", default="", help=_h("label"))
    sc.add_argument("--open", action="store_true", help=_h("open"))

    ls = sub.add_parser("list", parents=[common], help=_h("list"))
    ls.add_argument("--level", choices=levels, default=Level.DEEP.value, help=_h("level"))

    ls.add_argument("--json", action="store_true", help=_h("json"))

    rs = sub.add_parser("runs", parents=[common], help=_h("runs"))
    rs.add_argument("--json", action="store_true", help=_h("json"))

    dv = sub.add_parser("devices", parents=[common], help=_h("devices"))
    dv.add_argument("--json", action="store_true", help=_h("json"))

    pc = sub.add_parser("pc", parents=[common], help=_h("pc"))
    pc.add_argument("--json", action="store_true", help=_h("json"))

    c = sub.add_parser("compare", parents=[common], help=_h("compare"))
    c.add_argument("runs", nargs="+", help=_h("run_refs"))
    c.add_argument("--open", action="store_true", help=_h("open"))

    rp = sub.add_parser("report", parents=[common], help=_h("report"))
    rp.add_argument("run", nargs="?", default="latest", help=_h("run_ref"))
    rp.add_argument("--open", action="store_true", help=_h("open"))

    f = sub.add_parser("fetch", parents=[common], help=_h("fetch"))
    f.add_argument("--level", choices=levels, default=Level.STANDARD.value, help=_h("level"))
    f.add_argument("--yes", action="store_true", help=_h("yes"))

    cl = sub.add_parser("clean", parents=[common], help=_h("clean"))
    cl.add_argument("--downloads", action="store_true", help=_h("clean_downloads"))

    hp = sub.add_parser("help", parents=[common], help=_h("help"))
    hp.add_argument("topic", nargs="?", default="", help=_h("help_topic"))

    cf = sub.add_parser("config", parents=[common], help=_h("config"))
    cf.add_argument("setting", choices=SETTINGS, help=_h("config_setting"))
    cf.add_argument("value", nargs="?", help=_h("config_value"))
    for name, command in sub.choices.items():
        command.description = _h(name)
        command.epilog = render(T(f"cli.examples.{name}", cmd=cli_help.launcher()))
        command.formatter_class = argparse.RawDescriptionHelpFormatter
    return p


def _module_help(argv: Sequence[str]) -> list[str]:
    """`bench audio --help` reads as `bench help audio`, like every other name with --help."""
    reg = registry.load()
    names = {*(d.id for d in reg.domains), *(b.id for b in reg.benchmarks)}
    if argv and argv[0] in names and {"-h", "--help"} & set(argv[1:]):
        return ["help", argv[0], *(a for a in argv[1:] if a not in ("-h", "--help"))]
    return list(argv)


def _gpu(wanted: str) -> gpus.GpuChoice | None:
    """The GPU to test, said when the PC has more than one. If the GPUs cannot be listed a
    named one cannot be honoured; otherwise each tool uses the first it finds, and it is said."""
    try:
        found = gpus.present()
    except (ImportError, OSError, RuntimeError) as exc:
        if wanted.strip():
            raise UsageError(T("gpus.cannot_list", error=str(exc))) from exc
        say(T("gpus.cannot_list", error=str(exc)))
        return None
    choice = gpus.choose(found, wanted)
    if choice is not None and len(found) > 1:
        others = [g.main.name for g in choice.others]
        every = other_gpus.wants_all(wanted)
        name = choice.main.name
        say(T("gpus.testing_all" if every else "gpus.testing_one", gpu=name, others=others))
    return choice


def cmd_run(args: argparse.Namespace, paths: BenchPaths) -> int:
    reg = registry.load()
    info = platform_mod.current()
    options = Options(
        drives=args.drive,
        gpu=args.gpu,
        audio_device=args.audio_device,
        audio_loopback=args.audio_loopback,
        game_process=args.game_process,
        capture_seconds=args.capture_seconds,
        yes=args.yes,
        offline=args.offline,
    )
    level = Level(args.level)
    the_plan = plan(reg, level, info, options, args.domains, args.only, args.exclude)
    gpu = None
    if any(b.per_gpu for b in the_plan.runnable):
        gpu = _gpu(options.gpu)
    elif options.gpu.strip():
        say(T("gpus.no_test"))
    say(
        T(
            "cli.run.header",
            version=__version__,
            level=T(f"level.{level.value}"),
            host=info.hostname,
            platform=info.key,
            admin=T("common.yes" if info.is_admin else "common.no"),
        )
    )
    say(T("cli.run.plan", runnable=len(the_plan.runnable), not_here=len(the_plan.not_here)))
    pre = preflight.check()
    show_preflight(pre)
    if (
        pre.level == "critical"
        and not args.force
        and not _Out.to.confirm(T("preflight.confirm_critical"))
    ):
        say(T("preflight.stopped"))
        return 3
    with temporary_space(paths, args.temp_dir) as (run_paths, location):
        state = {**pre.as_dict(), "storage": location.as_dict()}
        out = _Out.to
        runner = Runner(
            reg, run_paths, info, options, level, args.label, out.say, out.confirm, out.event, gpu
        )
        record = runner.run(the_plan, preflight=state)
    if not (args.domains or args.only or args.exclude):
        first_reference(record, paths, reg)
    outputs = report_render.write(record, reg, peers.find(record, paths, reg), cli_help.launcher())
    counts = {s: sum(1 for r in record.results if r.status == s) for s in Status}
    say(
        T(
            "cli.run.done",
            summary=[
                T("cli.run.count", n=n, status=T(f"status.{s.value}"))
                for s, n in counts.items()
                if n
            ],
        )
    )
    for path in (*outputs, record.path / "logs" / "run.log"):
        say(f"  {path}")
    _Out.to.event("report", report=str(outputs[0]), folder=str(record.path))
    if args.open:
        footprint.open_for_user(outputs[0])
    return 1 if counts[Status.FAILED] else 0


@contextmanager
def temporary_space(
    paths: BenchPaths, temp_dir: str = ""
) -> Iterator[tuple[BenchPaths, footprint.Location]]:
    """The lock and the temporary folder of one run. Whatever happens inside — success, error,
    Ctrl+C — the user is told which folders were used and what is left to delete."""
    with run_lock(paths.lock):
        show_cleaned(footprint.clean(paths), T("footprint.cleaned_previous"))
        location = footprint.locate(paths, temp_dir)
        for text in footprint.notice(location):
            say(text)
        left: list[tuple[Path, str]] = []
        try:
            with footprint.session(paths, location, lambda f, e: left.append((f, e))) as inner:
                yield inner, location
        finally:
            say(T("footprint.used", home=str(paths.root)))
            if not left:
                say(T("footprint.temp_removed", folder=str(location.temp)))
            for folder, error in left:
                say(
                    T(
                        "footprint.temp_left",
                        folder=str(folder),
                        error=error,
                        cmd=cli_help.launcher(),
                    )
                )
            for folder in footprint.outside_folders(paths):
                if folder != location.temp:
                    say(T("footprint.outside_left", folder=str(folder), cmd=cli_help.launcher()))


def show_cleaned(items: list[footprint.Cleaned], title: UserText) -> None:
    if items:
        say(title)
    for item in items:
        if item.error:
            say(T("footprint.not_cleaned", folder=str(item.folder), error=item.error))
        else:
            say(T("footprint.cleaned", folder=str(item.folder), mb=item.size_bytes / 1e6))


def cmd_clean(args: argparse.Namespace, paths: BenchPaths) -> int:
    extra: tuple[Path, ...] = ()
    if args.downloads:
        # uv itself is running this command: its program folder stays.
        tools = [p for p in paths.tools.glob("*") if p.name != "uv"]
        extra = (*(paths.root / "cache").glob("*"), *tools)
    with run_lock(paths.lock):
        items = footprint.clean(paths, extra)
    show_cleaned(items, T("footprint.clean_title"))
    if not items:
        say(T("footprint.nothing"))
    say(T("footprint.remove_all", home=str(paths.root), results=str(paths.results)))
    return 1 if any(i.error for i in items) else 0


def cmd_help(args: argparse.Namespace, paths: BenchPaths) -> int:
    reg = registry.load()
    info = platform_mod.current()
    store = ToolStore(paths, reg.tools, info.key)
    print(cli_help.show(getattr(args, "topic", ""), _parser(), reg, info, store))
    return 0


def show_preflight(pre: preflight.Preflight) -> None:
    say(
        T(
            f"preflight.status.{pre.level}",
            available=pre.ram_available_gb,
            total=pre.ram_total_gb,
            cpu=pre.cpu_pct,
        )
    )
    if pre.level == "ok":
        return
    say(T("preflight.top_memory"))
    for c in pre.top_memory:
        say(T("preflight.consumer", name=c.name, pid=c.pid, memory=c.memory_gb, cpu=c.cpu_pct))
    if pre.cpu_pct > 0 and pre.top_cpu and pre.top_cpu[0].cpu_pct > 1:
        say(T("preflight.top_cpu"))
        for c in pre.top_cpu:
            say(T("preflight.consumer", name=c.name, pid=c.pid, memory=c.memory_gb, cpu=c.cpu_pct))
    for tip in pre.advice:
        say(tip)


def cmd_list(args: argparse.Namespace) -> int:
    reg = registry.load()
    info = platform_mod.current()
    if args.json:
        print(json.dumps(app_data.catalog(reg, info, BenchPaths.default())))
        return 0
    store = ToolStore(BenchPaths.default(), reg.tools, info.key)
    level = Level(args.level)
    for dom in reg.domains:
        print(f"\n## {dom.id} — {render(dom.title)}\n   {render(dom.summary)}")
        for b in reg.benchmarks:
            if b.domain != dom.id or not level.includes(b.min_level):
                continue
            notes: list[UserText] = []
            if info.os not in b.platforms:
                notes.append(T("cli.list.not_on", os=info.os))
            if b.opt_in:
                notes.append(T("cli.list.option", option="--" + b.opt_in.replace("_", "-")))
            for t in b.tools_for(level, info.os):
                asset = asset_for(reg.tools[t], info.key)
                if asset is not None:
                    notes.append(
                        T("cli.list.tool_present", tool=reg.tools[t].title)
                        if store.installed(t)
                        else T("cli.list.tool_download", tool=reg.tools[t].title, mb=asset.size_mb)
                    )
            extra = "".join(f"  [{render(n)}]" for n in notes)
            print(
                f" - {b.id:<28} {render(T(f'level.{b.min_level.value}')):<10} "
                f"{render(b.title)}{extra}"
            )
    return 0


def cmd_runs(args: argparse.Namespace, paths: BenchPaths) -> int:
    if args.json:
        print(json.dumps(app_data.runs(paths)))
        return 0
    runs = results.list_runs(paths)
    if not runs:
        say(T("cli.runs.none", folder=str(paths.results)))
        return 0
    for run_dir in runs:
        try:
            rec = results.load(run_dir)
        except (OSError, UsageError) as exc:
            why = exc.args[0] if isinstance(exc, UsageError) else str(exc)
            say(T("cli.runs.unreadable", path=str(run_dir), error=why))
            continue
        ok = sum(1 for r in rec.results if r.status == Status.OK)
        say(
            T(
                "cli.runs.line" if rec.meta.complete else "cli.runs.line_incomplete",
                path=str(run_dir.relative_to(paths.results)),
                ok=ok,
                total=len(rec.results),
            )
        )
    return 0


def cmd_pc(args: argparse.Namespace, _paths: BenchPaths) -> int:
    """The check made before every run, alone."""
    pre = preflight.check()
    if args.json:
        print(json.dumps(app_data.pc_state(pre)))
    else:
        show_preflight(pre)
    return 0


def cmd_devices(args: argparse.Namespace, _paths: BenchPaths) -> int:
    found = device_list.read()
    if args.json:
        print(json.dumps(device_list.as_dict(found)))
    else:
        print("\n".join(device_list.lines(found)))
    return 0


def cmd_compare(args: argparse.Namespace, paths: BenchPaths) -> int:
    if len(args.runs) < 2:
        raise UsageError(T("cli.compare.need_two"))
    records = [results.load(results.resolve(paths, ref)) for ref in args.runs]
    out = compare_mod.write(records, registry.load(), paths)
    for o in out:
        print(o)
    if args.open:
        footprint.open_for_user(out[0])
    return 0


def cmd_report(args: argparse.Namespace, paths: BenchPaths) -> int:
    record = results.load(results.resolve(paths, args.run))
    reg = registry.load()
    out = report_render.write(record, reg, peers.find(record, paths, reg), cli_help.launcher())
    for o in out:
        print(o)
    if args.open:
        footprint.open_for_user(out[0])
    return 0


def cmd_fetch(args: argparse.Namespace, paths: BenchPaths) -> int:
    reg = registry.load()
    info = platform_mod.current()
    options = Options(yes=args.yes)
    the_plan = plan(reg, Level(args.level), info, options)
    runner = Runner(reg, paths, info, options, Level(args.level), "", say, _Out.to.confirm)
    with run_lock(paths.lock):
        missing = runner.prepare_tools(the_plan.runnable)
    for tool_id, why in missing.items():
        say(T("cli.fetch.not_downloaded", tool=tool_id, reason=why))
    return 1 if missing else 0


def first_reference(record: results.RunRecord, paths: BenchPaths, reg: registry.Registry) -> None:
    """Without a reference, a full run becomes 100 for the next ones, and the user is told."""
    level = record.meta.level
    if peers.saved(paths, level) or not record.meta.complete:
        return
    if peers.measures_performance(record, reg):
        states = [r.conditions for r in record.results]
        if any(conditions.was_in_standby(c) or conditions.standby_unknown(c) for c in states):
            say(T("cli.config.reference_standby"))
            return
        if any(c.get("on_battery") for c in states):
            say(T("cli.config.reference_battery"))
            return
        peers.save(paths, level, record)
        say(T("cli.config.reference_first", run=record.meta.run_id, cmd=cli_help.launcher()))


def config_reference(value: str | None, paths: BenchPaths) -> int:
    if value is None:
        for level in Level:
            run = peers.saved(paths, level.value) or T("cli.config.reference_none")
            say(T("cli.config.reference_current", level=T(f"level.{level.value}"), run=run))
        return 0
    if value == "none":
        for level in Level:
            peers.save(paths, level.value, None)
        say(T("cli.config.reference_removed"))
        return 0
    record = results.load(results.resolve(paths, value))
    if not record.path.resolve().is_relative_to(paths.results.resolve()):
        raise UsageError(T("cli.config.reference_outside", folder=str(paths.results)))
    if not record.meta.complete:
        raise UsageError(T("cli.config.reference_incomplete", run=record.meta.run_id))
    if not peers.measures_performance(record, registry.load()):
        raise UsageError(T("cli.config.reference_unfit", run=record.meta.run_id))
    peers.save(paths, record.meta.level, record)
    level_name = T(f"level.{record.meta.level}")
    say(T("cli.config.reference_saved", level=level_name, run=record.meta.run_id))
    return 0


def cmd_config(args: argparse.Namespace, paths: BenchPaths) -> int:
    if args.setting == "reference":
        return config_reference(args.value, paths)
    if args.value is not None and args.value not in LANG_CHOICES:
        raise UsageError(T("cli.config.lang_unknown", value=args.value, choices=list(LANG_CHOICES)))
    if args.value is None:
        saved = i18n.saved_language(paths.config) or i18n.AUTO
        say(T("cli.config.lang_current", saved=saved, effective=i18n.current()))
        return 0
    i18n.save_language(paths.config, args.value)
    i18n.set_language(i18n.resolve(None, paths.config))
    say(T("cli.config.lang_saved", value=args.value, effective=i18n.current()))
    return 0


def _pre_language(argv: Sequence[str] | None, paths: BenchPaths) -> None:
    pre = argparse.ArgumentParser(add_help=False)
    pre.add_argument("--lang", choices=LANG_CHOICES)
    known, _ = pre.parse_known_args(argv)
    i18n.set_language(i18n.resolve(known.lang, paths.config))


COMMANDS = {
    "run": cmd_run,
    "pc": cmd_pc,
    "devices": cmd_devices,
    "compare": cmd_compare,
    "report": cmd_report,
    "fetch": cmd_fetch,
    "config": cmd_config,
    "clean": cmd_clean,
    "help": cmd_help,
}


def main(argv: Sequence[str] | None = None) -> int:
    code = 1  # of a crash: its traceback goes to stderr
    try:
        code = _main(argv)
    finally:
        _Out.to.event("end", code=code)  # nothing follows it
    return code


def _main(argv: Sequence[str] | None) -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", line_buffering=True)
    paths = BenchPaths.default()
    argv = _module_help(sys.argv[1:] if argv is None else argv)
    _pre_language(argv, paths)
    args = _parser().parse_args(argv)
    _Out.to = JsonLines(sys.stdin) if getattr(args, "events", False) else Terminal()
    try:
        if args.command == "scan":
            # A run of the state-of-the-PC domains with the defaults of every other option.
            run_args = _parser().parse_args(["run", "--level", Level.QUICK.value])
            state = registry.DomainKind.STATE
            run_args.domains = tuple(d.id for d in registry.load().domains if d.kind is state)
            run_args.label = args.label or "scan"
            run_args.open = args.open
            run_args.force = True  # a scan is light: report the state, never refuse
            return cmd_run(run_args, paths)
        if args.command == "list":
            return cmd_list(args)
        if args.command == "runs":
            return cmd_runs(args, paths)
        return COMMANDS[args.command or "help"](args, paths)
    except (UsageError, FileNotFoundError, RunLockedError, i18n.CatalogError) as exc:
        first = exc.args[0] if exc.args else exc
        say(T("cli.error", message=first if isinstance(first, i18n.Text) else str(first)))
        return 2
    except KeyboardInterrupt:
        return 130
