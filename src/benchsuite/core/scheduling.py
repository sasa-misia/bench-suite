"""Priority and power saving of the programs a test runs: what each test needs, asked for each
process alone, and what the system really gave, read back.

A test runs at normal priority, like the programs it stands for, unless its measurement needs high
priority (`HIGH_PRIORITY_TESTS` in the parameters says which and why). Never the Realtime class of
Windows. On Windows the processes of a test are also taken out of the power saving that slows down
programs in the background (EcoQoS): without a choice, Windows infers one by itself. No setting
of the system is changed, and it all ends with the processes.

Assumptions: the choice is made for this process and those it starts, one by one, because a child
does not get it from its parent (Microsoft does not say; seen on Windows 11 on 2026-12-29). Programs
those start in turn (the Blender behind its launcher, compilers behind compilers) are left to
Windows and not listed: the report says so. What is read is the state when a program starts.
"""

from __future__ import annotations

import ctypes
import logging
import multiprocessing
import os
import sys
from collections.abc import Iterator, Mapping
from contextlib import contextmanager
from dataclasses import asdict, dataclass
from enum import StrEnum
from typing import Any

from benchsuite.parameters.core import (
    HIGH_PRIORITY_TESTS,
    WINDOWS_POWER_THROTTLING_CLASS,
    WINDOWS_POWER_THROTTLING_SPEED,
    WINDOWS_POWER_THROTTLING_VERSION,
    WINDOWS_PRIORITY_CLASSES,
    WINDOWS_PROCESS_QUERY_LIMITED_INFORMATION,
    WINDOWS_PROCESS_SET_INFORMATION,
    WINDOWS_STILL_ACTIVE,
)

log = logging.getLogger("bench.scheduling")


class Priority(StrEnum):
    NORMAL = "normal"
    HIGH = "high"


class PowerSaving(StrEnum):
    OFF = "off"
    ON = "on"
    SYSTEM = "system"  # Windows decides by itself
    UNKNOWN = "unknown"  # Windows did not say


@dataclass(frozen=True)
class Given:
    """What one program ran with. `priority` None: the system did not say. `power_saving` None:
    the system has no such setting."""

    program: str
    asked: str
    priority: str | None
    power_saving: str | None


class _PowerThrottlingState(ctypes.Structure):
    _fields_ = [
        ("version", ctypes.c_ulong),
        ("control", ctypes.c_ulong),
        ("state", ctypes.c_ulong),
    ]


def needed(bench_id: str) -> Priority:
    return Priority.HIGH if bench_id in HIGH_PRIORITY_TESTS else Priority.NORMAL


_seen: list[Given] = []


@contextmanager
def recorded() -> Iterator[list[Given]]:
    """What the programs started inside ran with. One test at a time, as the runner does."""
    _seen.clear()
    adopt(os.getpid(), "bench-suite")
    found: list[Given] = []
    try:
        yield found
    finally:
        found += dict.fromkeys(_seen)  # each once, in order


def record(given: Given) -> None:
    _seen.append(given)
    if given.asked != given.priority or given.power_saving in (PowerSaving.ON, PowerSaving.SYSTEM):
        log.warning("not as asked: %s", given)


def correct(given: Given) -> None:
    """What a program says of itself, in place of what was seen as it started."""
    _seen[:] = [g for g in _seen if g.program != given.program]
    record(given)


def out_of_reach(program: str) -> None:
    """A program that nothing can be asked of from here: one that runs as administrator."""
    record(Given(program, Priority.NORMAL.value, None, PowerSaving.UNKNOWN.value))


def as_dicts(given: list[Given]) -> list[dict[str, Any]]:
    return [asdict(g) for g in given]


def creation_flags(priority: Priority) -> int:
    """For a program about to start; 0 outside Windows, where a program raises itself."""
    return WINDOWS_PRIORITY_CLASSES[priority.value] if sys.platform == "win32" else 0


def adopt(pid: int, program: str, asked: Priority = Priority.NORMAL) -> None:
    """Take a process that just started out of power saving, and record what it runs with."""
    if sys.platform == "win32":
        priority, saving = _windows(pid)
    else:
        priority, saving = _nice(pid), None
    record(Given(program, asked.value, priority, saving))


def adopt_workers(program: str) -> None:
    """The same for the processes `multiprocessing` started for a test."""
    for child in multiprocessing.active_children():
        if child.pid is not None:
            adopt(child.pid, program)


def _nice(pid: int) -> str | None:
    if sys.platform == "win32":
        return None
    try:
        nice = os.getpriority(os.PRIO_PROCESS, pid)
    except OSError as exc:  # already ended
        log.info("priority of %d not readable: %s", pid, exc)
        return None
    return Priority.NORMAL.value if nice == 0 else f"nice {nice}"


def _windows(pid: int) -> tuple[str | None, str | None]:
    if sys.platform != "win32":
        return None, None
    unknown = PowerSaving.UNKNOWN.value
    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel.OpenProcess.restype = ctypes.c_void_p
    access = WINDOWS_PROCESS_SET_INFORMATION | WINDOWS_PROCESS_QUERY_LIMITED_INFORMATION
    handle = ctypes.c_void_p(kernel.OpenProcess(access, False, pid))
    if not handle:
        log.warning("process %d not readable: error %d", pid, ctypes.get_last_error())
        return None, unknown
    try:
        size = ctypes.sizeof(_PowerThrottlingState)
        off = _PowerThrottlingState(
            WINDOWS_POWER_THROTTLING_VERSION, WINDOWS_POWER_THROTTLING_SPEED, 0
        )
        if not kernel.SetProcessInformation(
            handle, WINDOWS_POWER_THROTTLING_CLASS, ctypes.byref(off), size
        ):
            log.warning("power saving of %d not set: error %d", pid, ctypes.get_last_error())
        now = _PowerThrottlingState(WINDOWS_POWER_THROTTLING_VERSION, 0, 0)
        read = kernel.GetProcessInformation(
            handle, WINDOWS_POWER_THROTTLING_CLASS, ctypes.byref(now), size
        )
        priority = priority_name(kernel.GetPriorityClass(handle))
        ended = ctypes.c_ulong()
        kernel.GetExitCodeProcess(handle, ctypes.byref(ended))
        if not read or ended.value != WINDOWS_STILL_ACTIVE:  # an ended one answers "system"
            return priority, unknown
        return priority, power_saving(now.control, now.state)
    finally:
        kernel.CloseHandle(handle)


def priority_name(value: int) -> str | None:
    """The name of a Windows priority class, or its number; None when it could not be read."""
    names = {number: name for name, number in WINDOWS_PRIORITY_CLASSES.items()}
    return names.get(value, hex(value)) if value else None


def power_saving(control: int, state: int) -> str:
    if not control & WINDOWS_POWER_THROTTLING_SPEED:
        return PowerSaving.SYSTEM.value
    return (PowerSaving.ON if state & WINDOWS_POWER_THROTTLING_SPEED else PowerSaving.OFF).value


def given(conditions: Mapping[str, Any]) -> list[Given]:
    """From run.json, which is untrusted; empty for the runs that did not look."""
    listed = conditions.get("scheduling")
    out = []
    for item in listed if isinstance(listed, list) else []:
        if isinstance(item, dict):
            asked, priority, saving = (item.get(k) for k in ("asked", "priority", "power_saving"))
            out.append(
                Given(
                    str(item.get("program", "")),
                    str(asked),
                    None if priority is None else str(priority),
                    None if saving is None else str(saving),
                )
            )
    return out


def off_target(conditions: Mapping[str, Any]) -> bool:
    """A program ran at another priority than the one its test asks for. A latency measured without
    its high priority is not counted: `metric_workload` already keeps it apart."""
    normal = Priority.NORMAL.value
    return any(g.asked == normal and g.priority not in (normal, None) for g in given(conditions))


def out_of_power_saving(conditions: Mapping[str, Any]) -> bool:
    return any(g.power_saving == PowerSaving.OFF for g in given(conditions))
