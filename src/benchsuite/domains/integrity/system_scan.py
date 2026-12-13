"""integrity.system_scan: the operating system's own full verification, without repairing.

Windows: component store (DISM ScanHealth) and, at deep, every protected file (sfc /verifyonly).
Linux: installed packages against their recorded checksums. macOS: System Integrity Protection.
"""

from __future__ import annotations

import os
import re
import shutil
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Any

from benchsuite.core import proc
from benchsuite.core.context import Context
from benchsuite.core.i18n import T
from benchsuite.core.model import (
    BenchSkipped,
    BenchUnsupported,
    Better,
    Finding,
    Metric,
    Outcome,
    Severity,
)
from benchsuite.core.paths import repo_root
from benchsuite.domains.integrity.common import REPAIR_WINDOWS, finding, not_read
from benchsuite.parameters.integrity import (
    IMAGE_SCAN_TIMEOUT_S,
    MAX_PACKAGE_LINES,
    PACKAGE_VERIFY_TIMEOUT_S,
    SFC_LEVELS,
    SFC_TIMEOUT_S,
)

HEALTHY = "Healthy"
REPAIRABLE = "Repairable"
_CBS_LINE = re.compile(r"^(\d{4}-\d\d-\d\d \d\d:\d\d:\d\d), .*\[SR\] (.+)$")
# dpkg: "??5?????? c /etc/x"; rpm: "S.5....T.  c /etc/x". Third mark: 5 = checksum differs, ? = file
# not readable. Or "missing", followed by the reason when it is not simply absent.
_CHANGED = re.compile(
    r"^(?:missing|(?P<flags>[?.\w]{8,9}))\s+(?:(?P<attr>[cdglr])\s+)?(?P<path>/.+?)"
    r"(?P<denied> \(Permission denied\))?$"
)
CHECKSUM_MARK = 2  # position in the flags


@dataclass(frozen=True)
class PackageFiles:
    changed: list[str]  # program files that differ or are missing
    config: int  # changed configuration files: meant to be changed, so only counted
    unreadable: list[str]  # this user may not read them: neither intact nor damaged


def sfc_problems(cbs_log: str, since: datetime) -> tuple[int, list[str]]:
    """(result lines, problems) that sfc wrote to CBS.log after `since`. The log is always in
    English; what sfc prints is not."""
    lines = 0
    problems = []
    for line in cbs_log.splitlines():
        match = _CBS_LINE.match(line)
        if not match or datetime.strptime(match[1], "%Y-%m-%d %H:%M:%S") < since:
            continue
        lines += 1
        if match[2].startswith("Cannot"):
            problems.append(match[2])
    return lines, list(dict.fromkeys(problems))


def package_files(output: str) -> PackageFiles:
    changed, unreadable, config = [], [], 0
    for line in output.splitlines():
        match = _CHANGED.match(line.strip())
        if not match:
            continue
        mark = match["flags"][CHECKSUM_MARK] if match["flags"] else None
        if match["denied"] or mark == "?":
            unreadable.append(match["path"])
        elif mark not in (None, "5"):  # only date, owner or the like differ
            continue
        elif match["attr"] == "c":
            config += 1
        else:
            changed.append(match["path"])
    return PackageFiles(changed, config, unreadable)


def _windows(ctx: Context) -> Outcome:
    if not ctx.platform.is_admin:
        raise BenchSkipped(T("integrity.system_scan.needs_admin"))
    ctx.progress(T("integrity.system_scan.progress.image"))
    data = proc.powershell_json(
        repo_root() / "native" / "windows" / "integrity_image.ps1",
        timeout_s=IMAGE_SCAN_TIMEOUT_S,
        log_to=ctx.raw_dir / "image.log",
    )
    state = data.get("state")
    if not state:
        raise RuntimeError(f"component store scan failed: {data.get('error')}")
    findings: list[Finding] = []
    if state != HEALTHY:
        text = T("integrity.system_scan.image_damaged")
        severity = Severity.WARNING if state == REPAIRABLE else Severity.CRITICAL
        findings.append(finding("component_store", severity, text, str(state), REPAIR_WINDOWS))
    damaged = 0 if state == HEALTHY else 1
    if ctx.level.value in SFC_LEVELS:
        try:
            problems = _sfc(ctx)
        except (RuntimeError, OSError) as exc:
            # The result of the component store stays valid: it is reported with this failure.
            findings += not_read("integrity.system_scan", [f"sfc: {exc}"])
            problems = []
        damaged += len(problems)
        if problems:
            text = T("integrity.system_scan.files_damaged", count=len(problems))
            evidence = "; ".join(problems[:8])
            findings.append(
                finding("protected_files", Severity.CRITICAL, text, evidence, REPAIR_WINDOWS)
            )
    return _outcome(damaged, {"component_store": state}, findings)


def _sfc(ctx: Context) -> list[str]:
    ctx.progress(T("integrity.system_scan.progress.files"))
    root = Path(os.environ.get("SYSTEMROOT", "C:\\Windows"))
    since = datetime.now().replace(microsecond=0)
    proc.run(
        [root / "System32" / "sfc.exe", "/verifyonly"],
        timeout_s=SFC_TIMEOUT_S,
        check=False,  # a non-zero exit also means "problems found": the log says which
        log_to=ctx.raw_dir / "sfc.log",
    )
    log = (root / "Logs" / "CBS" / "CBS.log").read_text(encoding="utf-8", errors="replace")
    lines, problems = sfc_problems(log, since)
    if not lines:
        raise RuntimeError("sfc wrote no result in CBS.log: see sfc.log in the run folder")
    return problems


def _linux(ctx: Context) -> Outcome:
    if shutil.which("dpkg"):
        command = ["dpkg", "--verify"]
    elif shutil.which("rpm"):
        command = ["rpm", "-Va"]
    else:
        raise BenchUnsupported(T("integrity.system_scan.no_package_manager"))
    ctx.progress(T("integrity.system_scan.progress.packages"))
    result = proc.run(
        command,
        timeout_s=PACKAGE_VERIFY_TIMEOUT_S,
        check=False,  # exit 1 = differences found
        env={**os.environ, "LC_ALL": "C"},  # the output is read below
        log_to=ctx.raw_dir / "packages.log",
    )
    if result.returncode and not result.stdout.strip():
        raise RuntimeError(f"{command[0]} failed: {result.stderr.strip()[:300]}")
    found = package_files(result.stdout)
    files = found.changed
    findings = not_read(
        "integrity.system_scan", [f"{f}: permission denied" for f in found.unreadable]
    )
    if files:
        text = T("integrity.system_scan.packages_changed", count=len(files))
        evidence = "; ".join(files[:8])
        todo = T("integrity.repair.linux")
        findings.append(finding("package_files", Severity.WARNING, text, evidence, todo))
    info = {
        "package_manager": command[0],
        "changed_config_files": found.config,
        "changed_files": [{"path": f} for f in files[:MAX_PACKAGE_LINES]],
    }
    return _outcome(len(files), info, findings)


def _macos(ctx: Context) -> Outcome:
    result = proc.run(["/usr/bin/csrutil", "status"], log_to=ctx.raw_dir / "csrutil.log")
    status = result.stdout.strip()
    if "enabled" in status:
        return _outcome(0, {"system_integrity_protection": True}, [])
    if "disabled" not in status:
        raise RuntimeError(f"unexpected csrutil answer: {status[:200]}")
    text = T("integrity.system_scan.sip_off")
    found = [finding("sip_off", Severity.WARNING, text, status, T("integrity.repair.macos"))]
    return _outcome(1, {"system_integrity_protection": False}, found)


def _outcome(damaged: int, info: dict[str, Any], findings: list[Finding]) -> Outcome:
    title = T("integrity.system_scan.metric.damaged")
    metric = Metric.of("damaged", title, "count", Better.LOWER, damaged)
    return Outcome(metrics=[metric], info=info, findings=findings)


def run(ctx: Context) -> Outcome:
    return {"windows": _windows, "linux": _linux, "darwin": _macos}[ctx.platform.os](ctx)
