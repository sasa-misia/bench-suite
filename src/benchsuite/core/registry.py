"""Discovers domains: every subpackage of `benchsuite.domains` exposing DOMAIN, BENCHMARKS, TOOLS.

Adding a domain = adding a package; nothing else to edit (see docs/adding-a-benchmark.md).
"""

from __future__ import annotations

import importlib
import pkgutil
from collections.abc import Iterable
from dataclasses import dataclass
from enum import StrEnum
from functools import cache

from benchsuite import domains as domains_pkg
from benchsuite.core.i18n import T, Text
from benchsuite.core.model import Benchmark, Level, ToolSpec, UsageError


class DomainKind(StrEnum):
    """What a domain's numbers speak about: decides which ones become scores."""

    PERFORMANCE = "performance"
    CONNECTION = "connection"  # the network line: scored on its own, not part of the overall
    STATE = "state"  # health and contents of the PC: findings, never a score


@dataclass(frozen=True)
class DomainInfo:
    """A domain; its title and summary (the real use it stands for) are catalog entries
    `domain.<id>.title` / `domain.<id>.summary`."""

    id: str
    order: int  # position in plans and reports
    kind: DomainKind = DomainKind.PERFORMANCE

    @property
    def title(self) -> Text:
        return T(f"domain.{self.id}.title")

    @property
    def summary(self) -> Text:
        return T(f"domain.{self.id}.summary")


@dataclass(frozen=True)
class Registry:
    domains: tuple[DomainInfo, ...]
    benchmarks: tuple[Benchmark, ...]
    tools: dict[str, ToolSpec]

    def domain(self, domain_id: str) -> DomainInfo:
        for d in self.domains:
            if d.id == domain_id:
                return d
        raise UsageError(T("registry.unknown_domain", domain=domain_id))

    def select(
        self,
        level: Level,
        domains: Iterable[str] = (),
        only: Iterable[str] = (),
        exclude: Iterable[str] = (),
    ) -> list[Benchmark]:
        wanted_domains = set(domains)
        wanted_ids = set(only)
        excluded = set(exclude)
        known_ids = {b.id for b in self.benchmarks}
        known_domains = {d.id for d in self.domains}
        unknown = (wanted_ids | excluded) - known_ids - known_domains
        unknown |= wanted_domains - known_domains
        if unknown:
            raise UsageError(T("registry.unknown_selection", items=sorted(unknown)))
        chosen = []
        for bench in self.benchmarks:
            if bench.id in excluded or bench.domain in excluded:
                continue
            if wanted_ids:
                if bench.id in wanted_ids:  # explicit ids run at any level
                    chosen.append(bench)
                continue
            if wanted_domains and bench.domain not in wanted_domains:
                continue
            if level.includes(bench.min_level):
                chosen.append(bench)
        return chosen


@cache
def load() -> Registry:
    infos: list[DomainInfo] = []
    benches: list[Benchmark] = []
    tools: dict[str, ToolSpec] = {}
    for module_info in pkgutil.iter_modules(domains_pkg.__path__):
        module = importlib.import_module(f"{domains_pkg.__name__}.{module_info.name}")
        info: DomainInfo = module.DOMAIN
        infos.append(info)
        for bench in module.BENCHMARKS:
            if bench.domain != info.id or not bench.id.startswith(f"{info.id}."):
                raise ValueError(f"benchmark {bench.id} must be in domain {info.id}")
            benches.append(bench)
        for tool in module.TOOLS:
            if tool.id in tools and tools[tool.id] != tool:
                raise ValueError(f"tool {tool.id} declared twice with different specs")
            tools[tool.id] = tool
    ids = [b.id for b in benches]
    duplicates = {i for i in ids if ids.count(i) > 1}
    if duplicates:
        raise ValueError(f"duplicate benchmark ids: {sorted(duplicates)}")
    infos.sort(key=lambda d: d.order)
    order = {d.id: d.order for d in infos}
    benches.sort(key=lambda b: (order[b.domain], b.min_level.rank))
    missing_tools = {t for b in benches for t in b.tools} - tools.keys()
    if missing_tools:
        raise ValueError(f"benchmarks reference undeclared tools: {sorted(missing_tools)}")
    return Registry(tuple(infos), tuple(benches), tools)
