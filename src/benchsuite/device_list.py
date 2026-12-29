"""The devices of this PC a run can be pointed at, each with the value its option takes: GPUs
(`--gpu`), drives (`--drive`), audio outputs (`--audio-device`). For the app and `bench devices`.

Apart from the catalog of the tests: asking the drivers takes seconds, and devices are plugged in
later. A list that cannot be read carries the reason and is never an empty list.
"""

from __future__ import annotations

from collections import Counter
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from typing import Any, Generic, TypeVar

from benchsuite.core import gpus, volumes
from benchsuite.core.i18n import T, Text, UserText, render
from benchsuite.core.model import BenchUnsupported
from benchsuite.domains.audio import devices as audio

V = TypeVar("V")


@dataclass(frozen=True)
class Found(Generic[V]):
    items: tuple[V, ...]
    error: UserText = ""  # why the list could not be read; "": it was


@dataclass(frozen=True)
class Devices:
    gpus: Found[str]  # the main one first
    drives: Found[volumes.Volume]
    audio_outputs: Found[audio.Output]


def read() -> Devices:
    return Devices(
        _found(lambda: [g.name for g in gpus.present()]),
        _found(volumes.mounted),
        _found(lambda: audio.outputs(audio.load_sounddevice())),
    )


def _found(ask: Callable[[], Sequence[V]]) -> Found[V]:
    # What the drivers' libraries raise: wgpu a RuntimeError, PortAudio its own Exception.
    try:
        return Found(tuple(ask()))
    except BenchUnsupported as exc:
        first = exc.args[0] if exc.args else ""
        return Found((), first if isinstance(first, Text) else _reason(exc))
    except Exception as exc:  # the other lists are still worth showing, this one with its reason
        return Found((), _reason(exc))


def _reason(exc: Exception) -> str:
    return f"{type(exc).__name__}: {exc}"


def as_dict(devices: Devices) -> dict[str, Any]:
    return {
        "gpus": _list(devices.gpus, str),
        "drives": _list(
            devices.drives,
            lambda v: {
                "path": v.path,
                "name": v.name,
                "model": v.model,
                "size_gb": None if v.size_bytes is None else v.size_bytes / 1e9,
                "backing": v.backing.value,
            },
        ),
        "audio_outputs": _list(
            devices.audio_outputs,
            lambda o: {"value": o.value, "name": o.name, "host_api": o.host_api},
        ),
    }


def _list(found: Found[V], show: Callable[[V], Any]) -> dict[str, Any]:
    if found.error:
        return {"found": None, "error": render(found.error)}
    return {"found": [show(item) for item in found.items], "error": None}


def lines(devices: Devices) -> list[str]:
    """For the terminal: under each option, the value to write and what it is."""
    twins = Counter(devices.gpus.items)
    return [
        *_section("gpus", devices.gpus, lambda g: (g, _said("same_gpu") if twins[g] > 1 else "")),
        *_section("drives", devices.drives, _drive),
        *_section("audio", devices.audio_outputs, _audio),
    ]


def _said(key: str) -> str:
    return render(T(f"cli.devices.{key}"))


def _audio(output: audio.Output) -> tuple[str, str]:
    about = f"{output.name} · {output.host_api}"
    return (output.value, about) if output.value else ("—", f"{about} · {_said('same_name')}")


def _drive(volume: volumes.Volume) -> tuple[str, str]:
    size = "" if volume.size_bytes is None else f"{volume.size_bytes / 1e9:.0f} GB"
    if volume.backing is volumes.Backing.NO_DISK:
        size = ""  # what the service likes to say
    kind = "" if volume.backing is volumes.Backing.DISK else _said(volume.backing.value)
    return volume.path, " · ".join(t for t in (volume.name, volume.model, size, kind) if t)


def _section(key: str, found: Found[V], show: Callable[[V], tuple[str, str]]) -> list[str]:
    out = ["", render(T(f"cli.devices.{key}"))]
    if found.error:
        return [*out, "  " + render(T("cli.devices.unreadable", error=found.error))]
    rows = [show(item) for item in found.items] or [(render(T("cli.devices.none")), "")]
    width = max(len(value) for value, _ in rows)
    return [*out, *(f"  {value:<{width}}  {about}".rstrip() for value, about in rows)]
