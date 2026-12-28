"""What the app needs to draw its choices, as plain data: tests by module with times and
downloads, the state of the PC, the saved runs (docs/app-protocol.md)."""

from __future__ import annotations

from typing import Any

import psutil

from benchsuite import __version__
from benchsuite.core import gpus, i18n, preflight, results
from benchsuite.core.fetch import ToolStore
from benchsuite.core.i18n import T, UserText, render
from benchsuite.core.model import Benchmark, Level, Status, UsageError
from benchsuite.core.paths import BenchPaths
from benchsuite.core.platform import PlatformInfo
from benchsuite.core.registry import Registry
from benchsuite.core.runner import INVENTORY_ID
from benchsuite.report import peers


def catalog(reg: Registry, info: PlatformInfo, paths: BenchPaths) -> dict[str, Any]:
    store = ToolStore(paths, reg.tools, info.key)
    return {
        "version": __version__,
        "lang": i18n.current(),
        "host": info.hostname,
        "os": info.os,
        "admin": info.is_admin,
        "drives": _drives(),
        "gpus": _gpus(),
        "levels": [{"id": lv.value, "title": render(T(f"level.{lv.value}"))} for lv in Level],
        # MB still to download, by tool: tests share tools, so the app adds each one once.
        "downloads": {p.tool.id: p.asset.size_mb for p in store.pending(set(reg.tools))},
        "modules": [
            {
                "id": d.id,
                "title": render(d.title),
                "summary": render(d.summary),
                "kind": d.kind.value,
                "tests": [
                    _test(b, info, paths)
                    for b in reg.benchmarks
                    if b.domain == d.id and b.id != INVENTORY_ID  # part of every run
                ],
            }
            for d in reg.domains
        ],
    }


def pc_state(pre: preflight.Preflight) -> dict[str, Any]:
    """How ready the PC is right now. Apart from the catalog: it takes seconds."""
    keys = ("level", "ram_available_gb", "ram_total_gb", "cpu_pct", "on_battery")
    return {key: getattr(pre, key) for key in keys}


def _drives() -> list[str]:
    """Mounted disks the storage tests can be pointed at (optical and read-only ones left out)."""
    found = psutil.disk_partitions(all=False)
    return [p.mountpoint for p in found if p.fstype and "ro" not in p.opts.split(",")]


def _gpus() -> list[str] | None:
    """The main GPU first; None when they cannot be listed."""
    try:
        return [g.name for g in gpus.present()]
    except (ImportError, OSError, RuntimeError):
        return None


def _test(bench: Benchmark, info: PlatformInfo, paths: BenchPaths) -> dict[str, Any]:
    levels = [lv for lv in Level if lv.includes(bench.min_level)]
    own = bench.self_download_mb
    return {
        "id": bench.id,
        "title": render(bench.title),
        "what": render(bench.what),
        "available": info.os in bench.platforms,
        "option": bench.opt_in,  # the option it needs; empty: none
        "asks_admin": bench.asks_admin,
        "levels": {
            lv.value: {
                "minutes": bench.est_minutes.get(lv.value),  # null: no estimate
                "tools": list(bench.tools_for(lv, info.os)),
                "own_download_mb": 0.0 if own is None else own(paths, lv),
            }
            for lv in levels
        },
    }


def runs(paths: BenchPaths) -> dict[str, Any]:
    """The saved runs, newest first; those that cannot be read are listed with the reason."""
    out: list[dict[str, Any]] = []
    unreadable: list[dict[str, str]] = []
    for folder in reversed(results.list_runs(paths)):
        name = str(folder.relative_to(paths.results))
        try:
            rec = results.load(folder)
        except (OSError, UsageError) as exc:
            why: UserText = exc.args[0] if isinstance(exc, UsageError) else str(exc)
            unreadable.append({"folder": name, "why": render(why)})
            continue
        report = folder / "report.html"
        out.append(
            {
                "folder": name,
                "path": str(folder),
                "host": rec.meta.host,
                "level": rec.meta.level,
                "label": rec.meta.label,
                "started_at": rec.meta.started_at,
                "complete": rec.meta.complete,
                "ok": sum(1 for r in rec.results if r.status == Status.OK),
                "total": len(rec.results),
                "reference": peers.saved(paths, rec.meta.level) == name.replace("\\", "/"),
                "report": str(report) if report.is_file() else None,
            }
        )
    return {"runs": out, "unreadable": unreadable}
