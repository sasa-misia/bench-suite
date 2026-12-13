"""integrity.components: essential Windows files and drivers present and with a valid digital
signature, volumes healthy, PATH folders existing."""

from __future__ import annotations

import ntpath
import os
from collections.abc import Collection, Mapping, Sequence
from pathlib import Path
from typing import Any

from benchsuite.core import proc, signatures
from benchsuite.core.context import Context
from benchsuite.core.i18n import T
from benchsuite.core.model import Better, Finding, Metric, Outcome, Severity
from benchsuite.core.paths import repo_root
from benchsuite.core.signatures import Signature
from benchsuite.domains.integrity.common import REPAIR_WINDOWS, finding, not_read
from benchsuite.parameters.integrity import COMPONENTS_TIMEOUT_S, MAX_LISTED, SYSTEM_FILES

BAD = (signatures.ALTERED, signatures.NOT_TRUSTED)
BAD_OR_UNSIGNED = (*BAD, signatures.NOT_SIGNED)


def file_path(registered: str, windows_dir: str) -> str:
    """A driver's path as Windows registers it, as an ordinary path."""
    path = registered.removeprefix("\\??\\")
    if path.lower().startswith("\\systemroot\\"):
        return ntpath.join(windows_dir, path[len("\\systemroot\\") :])
    return path if ntpath.isabs(path) else ntpath.join(windows_dir, path)


def has_problem(s: Signature) -> bool:
    return s.exists is False or s.status in BAD_OR_UNSIGNED


def system_findings(files: Sequence[str], found: Mapping[str, Signature]) -> list[Finding]:
    """Essential files: each must exist and carry a valid signature."""
    read = [found[f.lower()] for f in files if f.lower() in found]
    missing = [s.path for s in read if s.exists is False]
    altered = [f"{s.path} ({s.status})" for s in read if s.exists and has_problem(s)]
    out = []
    if missing:
        text = T("integrity.components.missing_files", count=len(missing))
        evidence = "; ".join(missing)
        out.append(
            finding("system_files_missing", Severity.CRITICAL, text, evidence, REPAIR_WINDOWS)
        )
    if altered:
        text = T("integrity.components.altered_files", count=len(altered))
        evidence = "; ".join(altered)
        out.append(
            finding("system_files_altered", Severity.CRITICAL, text, evidence, REPAIR_WINDOWS)
        )
    return out


def driver_findings(
    drivers: Sequence[Mapping[str, Any]], found: Mapping[str, Signature]
) -> list[Finding]:
    missing, altered, unsigned = [], [], []
    for d in drivers:
        s = found.get(str(d.get("path") or "").lower())
        if s is None:
            continue
        label = f"{d['name']}: {s.path}"
        if s.exists is False:
            if not d.get("running"):  # a running driver was loaded from somewhere
                missing.append(label)
        elif s.status in BAD:
            altered.append(f"{label} ({s.status})")
        elif s.status == signatures.NOT_SIGNED:
            unsigned.append(label)
    out = []
    todo = T("integrity.components.driver_todo")
    if altered:
        text = T("integrity.components.altered_drivers", count=len(altered))
        out.append(finding("drivers_altered", Severity.CRITICAL, text, "; ".join(altered), todo))
    if unsigned:
        text = T("integrity.components.unsigned_drivers", count=len(unsigned))
        out.append(finding("drivers_unsigned", Severity.WARNING, text, "; ".join(unsigned), todo))
    if missing:
        text = T("integrity.components.missing_drivers", count=len(missing))
        out.append(finding("drivers_missing", Severity.WARNING, text, "; ".join(missing), todo))
    return out


def volume_findings(volumes: Sequence[Mapping[str, Any]]) -> list[Finding]:
    sick = [v for v in volumes if v.get("health") and v["health"] != "Healthy"]
    if not sick:
        return []
    evidence = "; ".join(f"{v['letter']}: {v['health']} ({v.get('status')})" for v in sick)
    text = T("integrity.components.volumes", count=len(sick))
    todo = T("integrity.components.volumes_todo")
    return [finding("volumes", Severity.WARNING, text, evidence, todo)]


def broken_path_entries(path: str) -> list[str]:
    entries = (e.strip().strip('"') for e in path.split(os.pathsep))
    return [e for e in dict.fromkeys(entries) if e and not Path(e).is_dir()]


def run(ctx: Context) -> Outcome:
    data = proc.powershell_json(
        repo_root() / "native" / "windows" / "integrity_components.ps1",
        timeout_s=COMPONENTS_TIMEOUT_S,
        log_to=ctx.raw_dir / "components.log",
    )
    errors = [str(e) for e in proc.as_list(data.get("collection_errors"))]
    root = os.environ.get("SYSTEMROOT", "C:\\Windows")
    drivers = [
        {**d, "path": file_path(d["path"], root) if d.get("path") else None}
        for d in proc.as_list(data.get("drivers"))
    ]
    files = [ntpath.join(root, f) for f in SYSTEM_FILES]
    ctx.progress(T("integrity.components.progress", count=len(files) + len(drivers)))
    paths = [*files, *(d["path"] for d in drivers if d.get("path"))]
    found, problems = signatures.read(paths, ctx.work_dir, ctx.raw_dir)
    if not any(s.status for s in found.values()):
        raise RuntimeError(f"no signature could be read: {problems[:1]}")
    errors += problems
    errors += [f"driver {d['name']}: no path" for d in drivers if not d.get("path")]
    errors += [f"{s.path}: signature {s.status}" for s in found.values() if _not_judged(s)]
    findings = system_findings(files, found) + driver_findings(drivers, found)
    findings += volume_findings(proc.as_list(data.get("volumes")))
    if broken := broken_path_entries(os.environ.get("PATH", "")):
        text = T("integrity.components.path_entries", count=len(broken))
        todo = T("integrity.components.path_todo")
        findings.append(finding("path_entries", Severity.INFO, text, "; ".join(broken), todo))
    running = {str(d["path"]).lower() for d in drivers if d.get("running")}
    errors += [f"{s.path}: file not found, but its driver runs" for s in _gone(found, running)]
    for s in _gone(found, running):
        del found[s.path.lower()]
    bad = [s for s in found.values() if has_problem(s)]
    good = [s for s in found.values() if s.exists and s.status == signatures.VALID]
    rows = [
        {
            "path": s.path,
            "status": s.status if s.exists else T("integrity.missing"),
            "signer": s.signer,
        }
        for s in bad[:MAX_LISTED]
    ]
    return Outcome(
        metrics=[
            Metric.of(
                "verified",
                T("integrity.components.metric.verified"),
                "count",
                Better.INFO,
                len(good),
            ),
            Metric.of(
                "problems",
                T("integrity.components.metric.problems"),
                "count",
                Better.LOWER,
                len(bad),
            ),
        ],
        info={"system_files": len(files), "drivers": len(drivers), "files_with_problems": rows},
        findings=findings + not_read("integrity.components", errors),
    )


def _not_judged(s: Signature) -> bool:
    """Present, but its signature says neither valid nor wrong (unreadable, unknown format)."""
    return s.exists is not False and s.status != signatures.VALID and not has_problem(s)


def _gone(found: Mapping[str, Signature], running: Collection[str]) -> list[Signature]:
    return [s for path, s in found.items() if s.exists is False and path in running]
