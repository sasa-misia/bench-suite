"""Keeps the PC awake during a run, and tells how long it was in standby during a test.

Nothing is configured: the request belongs to this process and ends with it, also after a crash.
It stops the automatic standby, not the user: closing the lid or pressing the power button still
suspends the PC, so every test also records the seconds spent in standby. On PCs with Modern
Standby programs keep running with the screen off, only slowed down: without this record the
numbers would look valid.
"""

from __future__ import annotations

import ctypes
import logging
import os
import subprocess
import sys
import time
import xml.etree.ElementTree as ET
from collections.abc import Iterator, Sequence
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import UTC, datetime

import psutil

from benchsuite.core import proc
from benchsuite.parameters.core import (
    INHIBITOR_START_S,
    STANDBY_EVENTS_READ,
    STANDBY_MIN_S,
    STANDBY_QUERY_TIMEOUT_S,
    WINDOWS_EXECUTION_CONTINUOUS,
    WINDOWS_EXECUTION_DISPLAY_REQUIRED,
    WINDOWS_EXECUTION_SYSTEM_REQUIRED,
    WINDOWS_INTERRUPT_TICKS_PER_S,
    WINDOWS_MODERN_STANDBY_EVENTS,
)

log = logging.getLogger("bench.awake")
EVENT_XML = "{http://schemas.microsoft.com/win/2004/08/events/event}"


@contextmanager
def keep() -> Iterator[bool]:
    """Ask the system to stay awake, screen included (on Modern Standby a dark screen is already
    standby). Yields whether the system accepted."""
    if sys.platform == "win32":
        flags = WINDOWS_EXECUTION_SYSTEM_REQUIRED | WINDOWS_EXECUTION_DISPLAY_REQUIRED
        held = _execution_state(WINDOWS_EXECUTION_CONTINUOUS | flags)
        try:
            yield held
        finally:
            _execution_state(WINDOWS_EXECUTION_CONTINUOUS)
        return
    inhibitor = _start_inhibitor(inhibitor_command(sys.platform, os.getpid()))
    try:
        yield inhibitor is not None
    finally:
        if inhibitor is not None:
            inhibitor.terminate()
            inhibitor.wait()


def _execution_state(flags: int) -> bool:
    if sys.platform != "win32":
        return False
    set_state = ctypes.WinDLL("kernel32").SetThreadExecutionState
    set_state.argtypes, set_state.restype = [ctypes.c_uint], ctypes.c_uint
    if set_state(flags):  # the previous state; 0 = refused
        return True
    log.warning("SetThreadExecutionState(%#x) refused", flags)
    return False


def inhibitor_command(system: str, pid: int) -> list[str]:
    """A system program that holds the request and ends by itself when process `pid` ends."""
    if system == "darwin":
        return ["/usr/bin/caffeinate", "-dims", "-w", str(pid)]
    wait = ["tail", f"--pid={pid}", "-f", "/dev/null"]
    return ["systemd-inhibit", "--what=idle:sleep", "--who=bench-suite", "--why=benchmark", *wait]


def _start_inhibitor(command: Sequence[str]) -> subprocess.Popen[bytes] | None:
    try:
        process = subprocess.Popen(
            command,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
    except OSError as exc:
        log.warning("cannot keep the PC awake: %s", exc)
        return None
    try:
        code = process.wait(INHIBITOR_START_S)
    except subprocess.TimeoutExpired:
        return process  # still running: it holds the request
    log.warning("cannot keep the PC awake: %s exited with %d", command[0], code)
    return None


# --- standby during a test --------------------------------------------------------------------


@dataclass(frozen=True)
class Mark:
    """A moment from which to count the standby."""

    at: datetime
    asleep_s: float  # suspended so far, from the system's clocks


@dataclass(frozen=True)
class PowerEvent:
    id: int
    at: datetime


def mark() -> Mark:
    return Mark(datetime.now(UTC), _asleep_clock())


def standby_since(start: Mark) -> float | None:
    """Seconds in standby since `start`; None when the system does not tell."""
    seconds = _asleep_clock() - start.asleep_s
    if sys.platform == "win32":
        # Programs run in Modern Standby, so the clocks do not see it: the events do.
        try:
            events = _read_events()
        except (proc.ProcessError, ET.ParseError, ValueError) as exc:
            log.warning("standby events not readable: %s", exc)
            return None
        boot = datetime.fromtimestamp(psutil.boot_time(), UTC)
        # The longer of the two: a sleep can begin inside a Modern Standby.
        seconds = max(seconds, standby_seconds(events, start.at, datetime.now(UTC), boot))
    return seconds if seconds >= STANDBY_MIN_S else 0.0


def _asleep_clock() -> float:
    """Seconds suspended: the clock that counts them minus the one that does not."""
    if sys.platform == "win32":
        kernel = ctypes.WinDLL("kernelbase")
        biased, unbiased = ctypes.c_ulonglong(), ctypes.c_ulonglong()
        kernel.QueryInterruptTime.restype = None
        kernel.QueryInterruptTime(ctypes.byref(biased))
        kernel.QueryUnbiasedInterruptTime(ctypes.byref(unbiased))
        return (biased.value - unbiased.value) / WINDOWS_INTERRUPT_TICKS_PER_S
    if sys.platform == "linux":
        return time.clock_gettime(time.CLOCK_BOOTTIME) - time.clock_gettime(time.CLOCK_MONOTONIC)
    if sys.platform == "darwin":
        # Both "raw": a clock that follows the time server would drift from the other.
        counting = time.clock_gettime(time.CLOCK_MONOTONIC_RAW)
        return counting - time.clock_gettime(time.CLOCK_UPTIME_RAW)
    raise NotImplementedError(sys.platform)


def _read_events() -> list[PowerEvent]:
    ids = " or ".join(f"EventID={i}" for i in WINDOWS_MODERN_STANDBY_EVENTS)
    query = f"*[System[Provider[@Name='Microsoft-Windows-Kernel-Power'] and ({ids})]]"
    result = proc.run(
        ["wevtutil.exe", "qe", "System", f"/q:{query}", "/f:xml", "/rd:true",
         f"/c:{STANDBY_EVENTS_READ}"],
        timeout_s=STANDBY_QUERY_TIMEOUT_S,
    )  # fmt: skip
    return parse_events(result.stdout)


def parse_events(text: str) -> list[PowerEvent]:
    """The events wevtutil prints one after the other, oldest first."""
    out = []
    for event in ET.fromstring(f"<events>{text}</events>"):
        number = event.findtext(f"{EVENT_XML}System/{EVENT_XML}EventID")
        created = event.find(f"{EVENT_XML}System/{EVENT_XML}TimeCreated")
        if number is None or created is None:
            raise ValueError("event without number or time")
        out.append(PowerEvent(int(number), datetime.fromisoformat(created.attrib["SystemTime"])))
    return sorted(out, key=lambda e: e.at)


def standby_seconds(
    events: Sequence[PowerEvent], start: datetime, end: datetime, boot: datetime
) -> float:
    """Seconds between `start` and `end` in Modern Standby. A test can start inside one; one
    that was open before the last `boot` ended with it, without its event."""
    enter, leave = WINDOWS_MODERN_STANDBY_EVENTS
    total, entered = 0.0, None
    for event in (*events, PowerEvent(leave, end)):  # still inside: until now
        if event.at < boot:
            continue
        if event.id == enter and entered is None:
            entered = event.at
        elif event.id == leave and entered is not None:
            total += max(0.0, (min(event.at, end) - max(entered, start)).total_seconds())
            entered = None
    return total
