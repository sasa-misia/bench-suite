"""pcstate.startup: what starts at logon/boot (non-Microsoft), broken entries, boot duration.

Read-only: entries are listed, never disabled or removed.
"""

from __future__ import annotations

import configparser
import os
import plistlib
import shutil
import statistics
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Any

from benchsuite.core import proc
from benchsuite.core.context import Context
from benchsuite.core.i18n import T, UserText, platform_text
from benchsuite.core.model import BenchUnsupported, Better, Metric, Outcome
from benchsuite.core.proc import as_list
from benchsuite.domains.pcstate.common import (
    NATIVE,
    collection_finding,
    exe_from_command,
    file_publishers,
    is_microsoft,
    norm,
    os_dirs,
)
from benchsuite.domains.pcstate.process_logic import third_party_services
from benchsuite.domains.pcstate.processes import list_services
from benchsuite.domains.pcstate.startup_logic import (
    BootSummary,
    StartupItem,
    boot_summary,
    findings,
    windows_items,
)
from benchsuite.parameters.pcstate import BOOT_EVENTS_MAX, STARTUP_TIMEOUT_S

SERVICE_SOURCE = T("pcstate.startup.source.service")


@dataclass(frozen=True)
class StartupScan:
    items: tuple[StartupItem, ...]  # publisher and existence filled in
    boot_events: tuple[dict[str, Any], ...] | None  # None = not readable (see errors)
    errors: tuple[str, ...]


# Same-session reuse: pcstate.programs runs right after pcstate.startup and needs the same
# entries; reading them twice would cost another PowerShell scan.
_LAST_WINDOWS_SCAN: dict[str, StartupScan] = {}


def startup_exes(ctx: Context) -> tuple[list[str], list[str]]:
    """Executables started at logon/boot (enabled entries), and the errors of the scan."""
    cached = _LAST_WINDOWS_SCAN.get("scan")
    scan = cached or scan_windows(ctx, include_boot=False)
    errors = [] if cached else list(scan.errors)  # a cached scan's errors are already reported
    return [i.exe for i in scan.items if i.exe and i.enabled], errors


def _exists(exe: str | None) -> bool | None:
    if not exe:
        return None
    if os.path.isabs(exe):
        return os.path.isfile(exe)
    return True if shutil.which(exe) else None  # bare name: found on PATH, else unknown


def scan_windows(ctx: Context, include_boot: bool) -> StartupScan:
    """Registry, Startup folders, logon/boot tasks and auto-start third-party services."""
    args = ["-MaxBootEvents", str(BOOT_EVENTS_MAX)]
    if not include_boot:
        args.append("-EntriesOnly")
    raw = proc.powershell_json(
        NATIVE / "pcstate_startup.ps1",
        args,
        timeout_s=STARTUP_TIMEOUT_S,
        log_to=ctx.raw_dir / "pcstate_startup.log",
    )
    errors = list(as_list(raw.get("collection_errors")))
    items = windows_items(raw)
    services, svc_errors = list_services()
    errors += svc_errors
    auto = [s for s in services if s.start_type == "automatic"]
    meta = file_publishers(
        [i.exe or "" for i in items] + [exe_from_command(s.binpath) or "" for s in auto],
        ctx.work_dir,
        ctx.raw_dir,
    )
    publishers: dict[str, str | None] = meta["publishers"]
    errors += meta["errors"]
    items = [
        replace(i, exists=_exists(i.exe), publisher=publishers.get(norm(i.exe)) if i.exe else None)
        for i in items
    ]
    for svc, exe, pub in third_party_services(auto, os_dirs("windows"), publishers):
        items.append(
            StartupItem(SERVICE_SOURCE, svc.display_name, svc.binpath, exe, True, _exists(exe), pub)
        )
    boot = raw.get("boot_events")
    scan = StartupScan(tuple(items), tuple(boot) if boot is not None else None, tuple(errors))
    _LAST_WINDOWS_SCAN["scan"] = scan
    return scan


def _desktop_items(folder: Path, source: UserText) -> list[StartupItem]:
    out = []
    for f in sorted(folder.glob("*.desktop")) if folder.is_dir() else []:
        cp = configparser.ConfigParser(interpolation=None, strict=False)
        cp.read(f, encoding="utf-8")
        entry = cp["Desktop Entry"] if cp.has_section("Desktop Entry") else {}
        command = entry.get("Exec", "")
        enabled = entry.get("Hidden", "false").lower() != "true" and (
            entry.get("X-GNOME-Autostart-enabled", "true").lower() != "false"
        )
        exe = command.split(" ")[0] if command else None
        out.append(StartupItem(source, f.name, command, exe, enabled, _exists(exe)))
    return out


def scan_linux() -> StartupScan:
    """XDG autostart (user entries override system ones by file name) + systemd --user units."""
    user = {
        i.name: i
        for i in _desktop_items(
            Path("~/.config/autostart").expanduser(), T("pcstate.startup.source.autostart_user")
        )
    }
    system = {
        i.name: i
        for i in _desktop_items(
            Path("/etc/xdg/autostart"), T("pcstate.startup.source.autostart_system")
        )
    }
    items = list({**system, **user}.values())
    errors = []
    if shutil.which("systemctl"):
        try:
            res = proc.run(
                ["systemctl", "--user", "list-unit-files", "--state=enabled", "--no-legend"],
                timeout_s=STARTUP_TIMEOUT_S,
            )
            for line in res.stdout.splitlines():
                unit = line.split()[0] if line.split() else ""
                if unit:
                    items.append(StartupItem("systemd --user", unit, unit, None, True))
        except proc.ProcessError as exc:
            errors.append(f"systemctl --user: {exc}")
    return StartupScan(tuple(items), None, tuple(errors))


def scan_darwin() -> StartupScan:
    """LaunchAgents/LaunchDaemons outside Apple's own (com.apple.*); best effort."""
    items, errors = [], []
    for folder in (
        Path("~/Library/LaunchAgents").expanduser(),
        Path("/Library/LaunchAgents"),
        Path("/Library/LaunchDaemons"),
    ):
        for f in sorted(folder.glob("*.plist")) if folder.is_dir() else []:
            if f.name.startswith("com.apple."):
                continue
            try:
                data = plistlib.loads(f.read_bytes())
            except (OSError, plistlib.InvalidFileException, ValueError) as exc:
                errors.append(f"{f}: {exc}")
                continue
            args = data.get("ProgramArguments") or [data.get("Program") or ""]
            exe = str(args[0]) if args and args[0] else None
            items.append(
                StartupItem(
                    str(folder),
                    f.name,
                    " ".join(map(str, args)),
                    exe,
                    not data.get("Disabled", False),
                    _exists(exe),
                )
            )
    return StartupScan(tuple(items), None, tuple(errors))


STATE = {
    True: T("pcstate.startup.state.enabled"),
    False: T("pcstate.startup.state.disabled"),
    None: T("pcstate.startup.state.unknown"),
}
EXISTS = {
    True: T("pcstate.startup.exists.yes"),
    False: T("pcstate.startup.exists.no"),
    None: T("pcstate.startup.exists.unknown"),
}


def _row(i: StartupItem) -> dict[str, Any]:
    return {
        "name": i.name,
        "origin": i.source,
        "status": STATE[i.enabled],
        "publisher": i.publisher,
        "file_exists": EXISTS[i.exists],
        "program": i.exe,
    }


def _boot_metrics(boot: BootSummary) -> list[Metric]:
    if not boot.boots_s:
        return []
    return [
        Metric.of(
            "boot_last_s",
            T("pcstate.startup.metric.boot_last_s"),
            "s",
            Better.LOWER,
            boot.boots_s[0],
            T("pcstate.startup.metric.boot_last_note"),
        ),
        Metric.of(
            "boot_recent_s",
            T("pcstate.startup.metric.boot_recent_s"),
            "s",
            Better.LOWER,
            list(boot.boots_s),
            T("pcstate.startup.metric.boot_recent_note", boots=len(boot.boots_s)),
        ),
    ]


def run(ctx: Context) -> Outcome:
    os_name = ctx.platform.os
    if os_name == "windows":
        scan = scan_windows(ctx, include_boot=True)
    elif os_name == "linux":
        scan = scan_linux()
    elif os_name == "darwin":
        scan = scan_darwin()
    else:
        raise BenchUnsupported(T("pcstate.startup.unsupported", os=os_name))
    third = [i for i in scan.items if not is_microsoft(i.publisher)]
    # Services are counted apart: Task Manager's "Startup apps" does not list them either.
    enabled = [i for i in third if i.enabled and i.source != SERVICE_SOURCE]
    services = [i for i in third if i.source == SERVICE_SOURCE]
    broken = [i for i in scan.items if i.exists is False]
    boot = boot_summary(scan.boot_events) if scan.boot_events else None
    metrics = [
        Metric.of(
            "startup_items",
            T("pcstate.startup.metric.startup_items"),
            "count",
            Better.LOWER,
            len(enabled),
        ),
        Metric.of(
            "startup_broken",
            T("pcstate.startup.metric.startup_broken"),
            "count",
            Better.LOWER,
            len(broken),
        ),
    ]
    if os_name == "windows":
        metrics.append(
            Metric.of(
                "startup_services",
                T("pcstate.startup.metric.startup_services"),
                "count",
                Better.LOWER,
                len(services),
            )
        )
    if boot:
        metrics += _boot_metrics(boot)
    out = findings(scan.items, enabled, boot, os_name)
    errors = list(scan.errors)
    if os_name == "windows" and scan.boot_events is None:
        errors.append("boot times (Diagnostics-Performance log): administrator required")
    out += collection_finding("pcstate.startup", errors, not ctx.platform.is_admin)
    rows = sorted(
        (i for i in scan.items if i.source != SERVICE_SOURCE),
        key=lambda i: (
            i.exists is not False,
            not i.enabled,
            is_microsoft(i.publisher),
            i.name.lower(),
        ),
    )
    info: dict[str, Any] = {
        "startup_entries": [_row(i) for i in rows],
        "startup_services": [
            _row(i) for i in sorted(services, key=lambda i: i.exists is not False)
        ],
        "state_rule": platform_text("pcstate.startup.info.state_rule", os_name),
        "microsoft_rule": platform_text("pcstate.startup.info.microsoft_rule", os_name),
        "workload": {"boot_events_max": BOOT_EVENTS_MAX},
    }
    if os_name == "windows":
        # Publishers are read only on Windows; elsewhere the count would be a false zero.
        info["microsoft_entries"] = sum(1 for i in scan.items if is_microsoft(i.publisher))
    if boot:
        info["last_boot"] = boot.last_time
        info["boot_main_path_s"] = boot.main_path_s
        info["boot_post_boot_s"] = boot.post_boot_s
        if boot.boots_s:
            info["boot_median_s"] = round(statistics.median(boot.boots_s), 1)
        info["boot_slowdowns"] = list(boot.slow_items)
    return Outcome(metrics=metrics, info=info, findings=out)
