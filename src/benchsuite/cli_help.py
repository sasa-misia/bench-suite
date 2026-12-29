"""`bench help [topic]`: the quick guide, or the details of a command, module or benchmark.

Everything listed comes from the registry and the catalogs, so it cannot go out of date.
"""

from __future__ import annotations

import argparse
import difflib
import shutil
import sys
import textwrap

from benchsuite.core.fetch import ToolStore, asset_for
from benchsuite.core.i18n import T, UserText, render
from benchsuite.core.model import Benchmark, Level, UsageError
from benchsuite.core.platform import PlatformInfo
from benchsuite.core.registry import DomainInfo, Registry
from benchsuite.parameters.report import HELP_MAX_WIDTH, HELP_NAME_WIDTH


def launcher() -> str:
    return r".\bench.ps1" if sys.platform == "win32" else "./bench.sh"


def _wrap(text: UserText, indent: str = "  ") -> str:
    width = min(shutil.get_terminal_size().columns, HELP_MAX_WIDTH)
    return textwrap.fill(
        render(text), width, initial_indent=indent, subsequent_indent=indent, break_on_hyphens=False
    )


def _row(name: str, text: UserText) -> str:
    width = min(shutil.get_terminal_size().columns, HELP_MAX_WIDTH)
    indent = " " * (HELP_NAME_WIDTH + 2)
    body = textwrap.fill(
        render(text), width, initial_indent=indent, subsequent_indent=indent, break_on_hyphens=False
    ).lstrip()
    if len(name) >= HELP_NAME_WIDTH:
        return f"  {name}\n{indent}{body}"
    return f"  {name:<{HELP_NAME_WIDTH}}{body}"


def _commands(parser: argparse.ArgumentParser) -> dict[str, argparse.ArgumentParser]:
    for action in parser._actions:
        if isinstance(action, argparse._SubParsersAction):
            return dict(action.choices)
    return {}


def guide(parser: argparse.ArgumentParser, reg: Registry) -> str:
    cmd = launcher()
    lines = [render(T("guide.title")), "", render(T("guide.start", cmd=cmd)), ""]
    lines.append(render(T("guide.commands")))
    for name, text in COMMAND_TEXT.items():
        if name in _commands(parser):
            lines.append(_row(name, text))
    lines += ["", render(T("guide.modules"))]
    lines += [_row(d.id, d.title) for d in reg.domains]
    lines += ["", render(T("guide.more", cmd=cmd)), "", render(T("guide.tidy", cmd=cmd))]
    return "\n".join(lines)


# Help of each command, in the order of the guide.
COMMAND_TEXT: dict[str, UserText] = {
    "run": T("cli.help.run"),
    "scan": T("cli.help.scan"),
    "pc": T("cli.help.pc"),
    "list": T("cli.help.list"),
    "devices": T("cli.help.devices"),
    "runs": T("cli.help.runs"),
    "report": T("cli.help.report"),
    "compare": T("cli.help.compare"),
    "fetch": T("cli.help.fetch"),
    "clean": T("cli.help.clean"),
    "config": T("cli.help.config"),
    "help": T("cli.help.help"),
}


def domain_help(domain: DomainInfo, reg: Registry) -> str:
    lines = [f"{domain.id} — {render(domain.title)}", "", _wrap(domain.summary), ""]
    for b in reg.benchmarks:
        if b.domain == domain.id:
            level = b.min_level.value  # as typed in --level
            lines.append(_row(b.id, T("guide.bench_row", title=b.title, level=level)))
    lines += ["", render(T("guide.run_domain", cmd=launcher(), domain=domain.id))]
    return "\n".join(lines)


def bench_help(b: Benchmark, reg: Registry, info: PlatformInfo, store: ToolStore) -> str:
    lines = [f"{b.id} — {render(b.title)}", "", _wrap(b.what), ""]
    facts: list[UserText] = [
        T("guide.fact.level", level=b.min_level.value),
        T("guide.fact.platforms", platforms=sorted(b.platforms)),
    ]
    if info.os not in b.platforms:
        facts.append(T("cli.list.not_on", os=info.os))
    if b.est_minutes:
        times = [
            T(
                "guide.fact.minutes_at",
                level=T(f"level.{lv.value}"),
                minutes=b.est_minutes[lv.value],
            )
            for lv in Level
            if lv.includes(b.min_level) and lv.value in b.est_minutes
        ]
        facts.append(T("guide.fact.minutes", times=times))
    if b.asks_admin:
        facts.append(T("runner.asks_admin"))
    if b.opt_in:
        facts.append(T("runner.needs_option", option="--" + b.opt_in.replace("_", "-")))
    for tool in dict.fromkeys(b.tools_for(Level.DEEP, info.os)):
        asset = asset_for(reg.tools[tool], info.key)
        if asset is None:
            facts.append(T("runner.tool_not_for_platform", tool=tool, platform=info.key))
        elif store.installed(tool):
            facts.append(T("cli.list.tool_present", tool=reg.tools[tool].title))
        else:
            facts.append(T("cli.list.tool_download", tool=reg.tools[tool].title, mb=asset.size_mb))
    lines += [f"  - {render(f)}" for f in facts]
    lines += ["", render(T("guide.run_bench", cmd=launcher(), bench=b.id))]
    return "\n".join(lines)


def show(
    topic: str,
    parser: argparse.ArgumentParser,
    reg: Registry,
    info: PlatformInfo,
    store: ToolStore,
) -> str:
    if not topic:
        return guide(parser, reg)
    commands = _commands(parser)
    if topic in commands:
        return commands[topic].format_help()
    for d in reg.domains:
        if d.id == topic:
            return domain_help(d, reg)
    for b in reg.benchmarks:
        if b.id == topic:
            return bench_help(b, reg, info, store)
    known = [*commands, *(d.id for d in reg.domains), *(b.id for b in reg.benchmarks)]
    near = difflib.get_close_matches(topic, known) or [b for b in known if topic in b]
    if near:
        raise UsageError(T("guide.unknown_near", topic=topic, near=near, cmd=launcher()))
    raise UsageError(T("guide.unknown", topic=topic, cmd=launcher()))
