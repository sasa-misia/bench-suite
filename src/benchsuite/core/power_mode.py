"""The power mode the user chose in the system settings (best performance, balanced, best
efficiency). On Windows it is a second setting on top of the power plan, which often stays
"Balanced" whatever the mode is."""

from __future__ import annotations

import ctypes
import logging
import sys
import uuid
from pathlib import Path

from benchsuite.parameters.core import (
    LINUX_PLATFORM_PROFILE,
    WINDOWS_BALANCED_PLAN,
    WINDOWS_POWER_MODES,
    WINDOWS_POWER_PLANS,
)

log = logging.getLogger("bench.power_mode")


def _active_plan() -> str | None:
    """GUID of the active power plan; None when Windows does not say."""
    if sys.platform != "win32":
        return None
    pointer = ctypes.c_void_p()
    error = ctypes.windll.powrprof.PowerGetActiveScheme(None, ctypes.byref(pointer))
    if error or not pointer.value:
        log.warning("active power plan not readable: error %s", error)
        return None
    try:
        size = len(uuid.UUID(int=0).bytes)
        return str(uuid.UUID(bytes_le=ctypes.string_at(pointer.value, size)))
    finally:
        ctypes.windll.kernel32.LocalFree(pointer)


def current() -> str | None:
    """`best_performance`, `balanced`, `best_efficiency`, or the system's own name or GUID when
    it is another one. None: the system has no such setting here, or did not say."""
    if sys.platform == "win32":
        plan = _active_plan()
        if plan != WINDOWS_BALANCED_PLAN:  # the mode acts on the Balanced plan only
            return WINDOWS_POWER_PLANS.get(plan) if plan is not None else None
        guid = (ctypes.c_byte * len(uuid.UUID(int=0).bytes))()
        try:
            error = ctypes.windll.powrprof.PowerGetEffectiveOverlayScheme(ctypes.byref(guid))
        except (AttributeError, OSError) as exc:  # Windows before 10 1709 has no power mode
            log.info("no power mode: %s", exc)
            return None
        if error:
            log.warning("power mode not readable: error %s", error)
            return None
        name = str(uuid.UUID(bytes_le=bytes(guid)))
        return WINDOWS_POWER_MODES.get(name, name)
    try:
        return Path(LINUX_PLATFORM_PROFILE).read_text(encoding="ascii").strip() or None
    except OSError:  # no such firmware setting (most desktops, macOS)
        return None
