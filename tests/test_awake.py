"""Keeping the PC awake, and the seconds of standby recorded with each test."""

from __future__ import annotations

import ctypes
import os
import sys
from datetime import UTC, datetime, timedelta

import pytest

from benchsuite.core import awake
from benchsuite.core.awake import PowerEvent, standby_seconds

START = datetime(2026, 12, 13, 12, 0, tzinfo=UTC)
END = START + timedelta(seconds=100)
BOOT = START - timedelta(days=1)

# Recorded on Windows 11 with `wevtutil qe System /f:xml /rd:true` (event data shortened).
RECORDED = "".join(
    "<Event xmlns='http://schemas.microsoft.com/win/2004/08/events/event'><System>"
    "<Provider Name='Microsoft-Windows-Kernel-Power' Guid='{331c3b3a-2005-44c2-ac5e-77220c37d6b4}'/>"
    f"<EventID>{number}</EventID><Version>3</Version><TimeCreated SystemTime='{at}'/>"
    "<Channel>System</Channel></System><EventData><Data Name='Reason'>12</Data></EventData></Event>"
    for number, at in ((507, "2026-12-13T19:34:23.3808582Z"), (506, "2026-12-13T19:17:07.9038961Z"))
)


def _at(number: int, seconds: float) -> PowerEvent:
    return PowerEvent(number, START + timedelta(seconds=seconds))


def test_recorded_events_are_read_oldest_first() -> None:
    entered, left = awake.parse_events(RECORDED)
    assert (entered.id, left.id) == (506, 507)
    # The "left" event itself reported a duration of 1035.477757 s.
    assert (left.at - entered.at).total_seconds() == pytest.approx(1035.48, abs=0.01)
    assert awake.parse_events("") == []


@pytest.mark.parametrize(
    ("events", "expected"),
    [
        ([], 0),
        ([_at(506, 10), _at(507, 30)], 20),
        ([_at(506, -50), _at(507, -10)], 0),  # before the test
        ([_at(506, -50), _at(507, 10)], 10),  # the test started in Modern Standby
        ([_at(506, -50)], 100),  # and never left it
        ([_at(506, 90)], 10),
        ([_at(507, 5)], 0),
        ([_at(506, -90_000)], 0),  # open before the last boot: a crash, not a standby
        ([_at(506, 0), _at(507, 10), _at(506, 50), _at(507, 55)], 15),
    ],
)
def test_standby_seconds(events: list[PowerEvent], expected: float) -> None:
    assert standby_seconds(events, START, END, BOOT) == pytest.approx(expected)


@pytest.mark.skipif(sys.platform != "win32", reason="Windows events")
def test_unreadable_events_are_unknown_not_zero(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(awake.proc, "run", _fail)
    assert awake.standby_since(awake.Mark(START, awake._asleep_clock())) is None


def _fail(*_args: object, **_kwargs: object) -> None:
    raise awake.proc.ProcessError("denied")


@pytest.mark.skipif(sys.platform != "win32", reason="Windows request")
def test_windows_request_is_held_and_released() -> None:
    def flags() -> int:
        """Setting CONTINUOUS alone returns the state that was active (and clears it)."""
        set_state = ctypes.WinDLL("kernel32").SetThreadExecutionState
        set_state.restype = ctypes.c_uint
        return int(set_state(ctypes.c_uint(0x80000000)))

    with awake.keep() as held:
        assert held and flags() == 0x80000003
    with awake.keep():
        pass  # not asked here: asking also releases, and would hide a missing release
    assert flags() == 0x80000000


def test_reading_noise_is_not_a_standby(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(awake, "_read_events", list)
    now = awake._asleep_clock()
    assert awake.standby_since(awake.Mark(START, now - 0.1)) == 0
    assert awake.standby_since(awake.Mark(START, now - 30)) == pytest.approx(30, abs=0.1)


def test_a_helper_that_cannot_start_is_reported_not_raised(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(awake, "INHIBITOR_START_S", 30.0)  # a busy PC starts Python slowly
    assert awake._start_inhibitor(["no-such-program-here"]) is None
    assert awake._start_inhibitor([sys.executable, "-c", "raise SystemExit(1)"]) is None


def test_helpers_end_with_this_process() -> None:
    pid = os.getpid()
    assert awake.inhibitor_command("darwin", pid)[-2:] == ["-w", str(pid)]
    assert f"--pid={pid}" in awake.inhibitor_command("linux", pid)


def test_this_system_tells_the_standby() -> None:
    seconds = awake.standby_since(awake.mark())
    assert seconds is not None and seconds >= 0
