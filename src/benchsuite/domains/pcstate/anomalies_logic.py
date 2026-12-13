"""Pure logic of pcstate.anomalies: which processes and settings deserve a look, and why.

It never says "malware": each signal is a fact with a known innocent explanation, and the
combination decides how visible the finding is. No I/O, tested on synthetic processes.
"""

from __future__ import annotations

import difflib
import ntpath
import posixpath
import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from enum import StrEnum
from typing import Any

from benchsuite.core import signatures
from benchsuite.core.i18n import T, Text, UserText
from benchsuite.core.model import Finding, Severity
from benchsuite.core.proc import as_list
from benchsuite.domains.pcstate.common import AREA
from benchsuite.parameters.anomalies import (
    COMMAND_PATTERNS,
    DOCUMENT_PROGRAMS,
    DOUBLE_EXTENSION,
    INTERPRETERS,
    LOOKALIKE_MIN_CHARS,
    PROTECTED_HOSTS,
    UNSIGNED_BUSY_CPU_PCT,
    UNUSUAL_UNIX_DIRS,
    UNUSUAL_WINDOWS_DIRS,
    WINDOWS_PROCESS_HOMES,
)


class Weight(StrEnum):
    STRONG = "strong"
    MEDIUM = "medium"
    WEAK = "weak"


@dataclass(frozen=True)
class Process:
    pid: int
    name: str
    exe: str | None
    parent: str | None
    command: str  # matched against patterns, never stored or shown
    cpu_pct: float | None = None
    signature: str | None = None  # Authenticode status; None = unknown or not Windows
    signer: str | None = None
    exe_exists: bool | None = None
    listens_on: tuple[int, ...] = ()  # ports reachable from other machines
    autostart: bool = False


@dataclass(frozen=True)
class Signal:
    id: str
    weight: Weight
    text: Text


@dataclass(frozen=True)
class Suspect:
    process: Process
    signals: tuple[Signal, ...]

    @property
    def severity(self) -> Severity:
        weights = [s.weight for s in self.signals]
        if Weight.STRONG in weights or weights.count(Weight.MEDIUM) > 1:
            return Severity.WARNING
        return Severity.INFO


def command_signals(command: str) -> list[Signal]:
    texts = {
        "coin_miner": T("pcstate.anomalies.signal.coin_miner"),
        "script_from_web": T("pcstate.anomalies.signal.script_from_web"),
        "download_and_run": T("pcstate.anomalies.signal.download_and_run"),
        "encoded_command": T("pcstate.anomalies.signal.encoded_command"),
    }
    return [
        Signal(name, Weight(weight), texts[name])
        for name, (pattern, weight) in COMMAND_PATTERNS.items()
        if re.search(pattern, command, re.IGNORECASE)
    ]


def _name_signals(p: Process, windows_dir: str) -> list[Signal]:
    """A Windows process name used outside its folder, or a name one letter away from one."""
    if not p.exe:
        return []
    name = ntpath.basename(p.exe).lower()
    folder = ntpath.normcase(ntpath.dirname(p.exe))
    root = ntpath.normcase(windows_dir)
    if name in WINDOWS_PROCESS_HOMES:
        homes = [ntpath.join(root, h).rstrip("\\") for h in WINDOWS_PROCESS_HOMES[name]]
        if folder not in homes:
            text = T("pcstate.anomalies.signal.masquerade", name=name)
            return [Signal("masquerade", Weight.STRONG, text)]
        return []
    if folder.startswith(root + "\\") or len(name) < LOOKALIKE_MIN_CHARS:
        return []
    for real in WINDOWS_PROCESS_HOMES:
        if len(real) >= LOOKALIKE_MIN_CHARS and _one_letter_apart(name, real):
            text = T("pcstate.anomalies.signal.lookalike", real=real)
            return [Signal("lookalike", Weight.STRONG, text)]
    return []


def _one_letter_apart(a: str, b: str) -> bool:
    """One letter added, removed, changed, or two neighbours swapped."""
    if a == b or abs(len(a) - len(b)) > 1:
        return False
    if sorted(a) == sorted(b):
        wrong = [i for i, (x, y) in enumerate(zip(a, b, strict=True)) if x != y]
        return len(wrong) == 2 and wrong[1] - wrong[0] == 1
    matched = sum(m.size for m in difflib.SequenceMatcher(None, a, b, False).get_matching_blocks())
    return max(len(a), len(b)) - matched == 1


def assess(p: Process, *, windows: bool, windows_dir: str = "C:\\Windows") -> list[Signal]:
    out = command_signals(p.command)
    exe = p.exe or ""
    if windows:
        out += _name_signals(p, windows_dir)
        lower = ntpath.normcase(exe)
        unusual = any(d in lower for d in UNUSUAL_WINDOWS_DIRS)
        if p.parent and p.parent.lower() in DOCUMENT_PROGRAMS and p.name.lower() in INTERPRETERS:
            text = T("pcstate.anomalies.signal.from_document", parent=p.parent)
            out.append(Signal("from_document", Weight.STRONG, text))
        out += _signature_signals(p)
    else:
        unusual = exe.startswith(UNUSUAL_UNIX_DIRS)
        if posixpath.basename(exe).startswith("."):
            out.append(Signal("hidden", Weight.MEDIUM, T("pcstate.anomalies.signal.hidden")))
    if unusual:
        # A signed program in the temporary folder is usually an installer or an updater.
        weight = Weight.WEAK if p.signature == signatures.VALID else Weight.MEDIUM
        out.append(Signal("unusual_folder", weight, T("pcstate.anomalies.signal.unusual_folder")))
    if re.search(DOUBLE_EXTENSION, exe or p.name, re.IGNORECASE):
        text = T("pcstate.anomalies.signal.double_extension")
        out.append(Signal("double_extension", Weight.STRONG, text))
    if p.exe_exists is False:
        out.append(Signal("file_gone", Weight.MEDIUM, T("pcstate.anomalies.signal.file_gone")))
    return out


def _signature_signals(p: Process) -> list[Signal]:
    if p.signature == signatures.ALTERED:
        return [Signal("altered", Weight.STRONG, T("pcstate.anomalies.signal.altered"))]
    if p.signature == signatures.NOT_TRUSTED:
        return [Signal("not_trusted", Weight.STRONG, T("pcstate.anomalies.signal.not_trusted"))]
    if p.signature != signatures.NOT_SIGNED:
        return []
    out = [Signal("unsigned", Weight.WEAK, T("pcstate.anomalies.signal.unsigned"))]
    if p.cpu_pct is not None and p.cpu_pct >= UNSIGNED_BUSY_CPU_PCT:
        text = T("pcstate.anomalies.signal.unsigned_busy", cpu=p.cpu_pct)
        out.append(Signal("unsigned_busy", Weight.MEDIUM, text))
    if p.listens_on:
        ports = [str(port) for port in p.listens_on]
        text = T("pcstate.anomalies.signal.unsigned_listening", ports=ports)
        out.append(Signal("unsigned_listening", Weight.WEAK, text))
    if p.autostart:
        text = T("pcstate.anomalies.signal.unsigned_autostart")
        out.append(Signal("unsigned_autostart", Weight.WEAK, text))
    return out


def suspects(
    processes: Sequence[Process], *, windows: bool, windows_dir: str = "C:\\Windows"
) -> list[Suspect]:
    """Processes with more than weak signals, most relevant first, one entry per program."""
    found: dict[tuple[str, tuple[str, ...]], Suspect] = {}
    for p in processes:
        signals = tuple(assess(p, windows=windows, windows_dir=windows_dir))
        if any(s.weight is not Weight.WEAK for s in signals):
            found.setdefault(
                ((p.exe or p.name).lower(), tuple(s.id for s in signals)), Suspect(p, signals)
            )
    order = {Severity.WARNING: 0, Severity.INFO: 1}
    return sorted(found.values(), key=lambda s: (order[s.severity], s.process.name.lower()))


# --- settings ------------------------------------------------------------------------------------


def _setting(name: str, message: Text, evidence: UserText) -> Finding:
    return Finding(
        f"pcstate.setting_{name}",
        Severity.WARNING,
        AREA,
        message,
        evidence=evidence,
        recommendation=T("pcstate.anomalies.setting.recommendation"),
        source=T("pcstate.anomalies.setting.source"),
    )


def setting_findings(raw: Mapping[str, Any], windows_dir: str = "C:\\Windows") -> list[Finding]:
    """Windows settings that differ from their normal value. A part that could not be read is
    None and gives no finding: it is listed in the collection errors."""
    out: list[Finding] = []
    logon = raw.get("winlogon") or {}
    shell = str(logon.get("shell") or "").strip().lower()
    if shell and shell not in ("explorer.exe", ntpath.join(windows_dir, "explorer.exe").lower()):
        out.append(_setting("shell", T("pcstate.anomalies.setting.shell"), shell))
    userinit = str(logon.get("userinit") or "").strip().lower().rstrip(",")
    expected = ntpath.join(windows_dir, "system32", "userinit.exe").lower()
    if userinit and userinit not in (expected, "userinit.exe"):
        out.append(_setting("userinit", T("pcstate.anomalies.setting.userinit"), userinit))
    appinit = raw.get("appinit") or {}
    if appinit.get("enabled") and appinit.get("dlls"):
        text = T("pcstate.anomalies.setting.appinit")
        out.append(_setting("appinit", text, str(appinit["dlls"])))
    if debuggers := as_list(raw.get("debuggers")):
        evidence = "; ".join(f"{d['program']} -> {d['debugger']}" for d in debuggers)
        out.append(_setting("debugger", T("pcstate.anomalies.setting.debugger"), evidence))
    if redirected := redirected_hosts(as_list(raw.get("hosts"))):
        text = T("pcstate.anomalies.setting.hosts")
        out.append(_setting("hosts", text, "; ".join(redirected)))
    if consumers := as_list(raw.get("wmi_consumers")):
        evidence = "; ".join(f"{c['name']} ({c['type']})" for c in consumers)
        out.append(_setting("wmi", T("pcstate.anomalies.setting.wmi"), evidence))
    proxy = raw.get("proxy") or {}
    address = (proxy.get("server") if proxy.get("enabled") else None) or proxy.get("auto_config")
    if address:
        out.append(
            Finding(
                "pcstate.setting_proxy",
                Severity.INFO,
                AREA,
                T("pcstate.anomalies.setting.proxy"),
                evidence=str(address),
                recommendation=T("pcstate.anomalies.setting.proxy_recommendation"),
            )
        )
    if detections := as_list(raw.get("detections")):
        out.append(
            Finding(
                "pcstate.antivirus_detections",
                Severity.WARNING,
                AREA,
                T("pcstate.anomalies.detections.message", count=len(detections)),
                evidence="; ".join(
                    f"{d['time']}: {', '.join(map(str, as_list(d.get('resources'))))}"
                    for d in detections[:5]
                ),
                recommendation=T("pcstate.anomalies.detections.recommendation"),
                source="Microsoft Defender (Get-MpThreatDetection)",
            )
        )
    return out


def redirected_hosts(lines: Sequence[str]) -> list[str]:
    """hosts entries that take over the address of an update or protection site. Whole parts of
    the name are compared: `reset.example.com` is not `eset.com`."""
    out = []
    for line in lines:
        names = line.lower().split()[1:]
        if any(f".{site}." in f".{name}." for name in names for site in PROTECTED_HOSTS):
            out.append(line)
    return out
