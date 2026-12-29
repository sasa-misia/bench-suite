"""Audio device selection through sounddevice (PortAudio), shared by the portable benchmarks.

Host API preference follows what a DAW would use: ASIO when the PortAudio build has it, then
WASAPI (exclusive mode first: it bypasses the Windows mixer like a pro driver), then the
native API of each OS. The chosen API, mode and any rejected mode are recorded in `info`.
"""

from __future__ import annotations

import importlib
import os
import sys
from dataclasses import dataclass
from types import ModuleType
from typing import Any

from benchsuite.core import names
from benchsuite.core.i18n import T, UserText
from benchsuite.core.model import BenchSkipped, BenchUnsupported
from benchsuite.parameters.audio import SAMPLE_RATE

ASIO = "ASIO"
HOSTAPI_PREFERENCE = (
    ASIO,
    "Windows WASAPI",
    "Core Audio",
    "JACK Audio Connection Kit",
    "ALSA",
    "Windows WDM-KS",
    "Windows DirectSound",
    "MME",
)
WASAPI = "Windows WASAPI"
KIND_TEXT = {"output": T("audio.kind.output"), "input": T("audio.kind.input")}


@dataclass(frozen=True)
class Endpoint:
    index: int
    name: str
    host_api: str
    channels: int
    default_rate: float


@dataclass(frozen=True)
class Output:
    """An output the user can choose; `value` is what `find` turns into exactly this one, None when
    its name does not tell it apart from another."""

    value: str | None
    name: str
    host_api: str


@dataclass(frozen=True)
class Mode:
    label: UserText  # e.g. T("audio.mode.wasapi_exclusive"), or the host API name
    rate: int
    extra: Any  # sounddevice extra_settings object or None
    exclusive: bool


def load_sounddevice() -> ModuleType:
    """The sounddevice module; BenchUnsupported with the fix when it or PortAudio is missing.
    The Windows and macOS wheels bundle PortAudio; on Linux it is a system library. On Windows
    the wheel's ASIO build is chosen (SD_ENABLE_ASIO, read by sounddevice at import, set
    only while importing it), so the ASIO driver of an interface is used, as a DAW would."""
    asio = sys.platform == "win32" and "SD_ENABLE_ASIO" not in os.environ
    if asio:
        os.environ["SD_ENABLE_ASIO"] = "1"
    try:
        return importlib.import_module("sounddevice")
    except OSError as exc:  # sounddevice raises OSError when the PortAudio library is missing
        reason = (
            T("audio.devices.unsupported.no_portaudio_linux", error=str(exc))
            if sys.platform.startswith("linux")
            else T("audio.devices.unsupported.no_portaudio", error=str(exc))
        )
        raise BenchUnsupported(reason) from exc
    except ImportError as exc:
        raise BenchUnsupported(
            T("audio.devices.unsupported.no_sounddevice", error=str(exc))
        ) from exc
    finally:
        if asio:
            del os.environ["SD_ENABLE_ASIO"]  # child processes keep the user's environment


def _rank(host_api: str) -> int:
    return (
        HOSTAPI_PREFERENCE.index(host_api)
        if host_api in HOSTAPI_PREFERENCE
        else len(HOSTAPI_PREFERENCE)
    )


def _endpoint(sd: ModuleType, index: int, kind: str) -> Endpoint:
    dev = sd.query_devices(index)
    api = sd.query_hostapis(dev["hostapi"])["name"]
    return Endpoint(
        index, dev["name"], api, int(dev[f"max_{kind}_channels"]), float(dev["default_samplerate"])
    )


def find(sd: ModuleType, choice: str, kind: str, host_api: str = "") -> Endpoint:
    """`kind` is "output" or "input". `choice` is "" (default device), an index or a name part.
    With `host_api`, only devices of that API are considered."""
    devices = list(sd.query_devices())
    apis = [a["name"] for a in sd.query_hostapis()]
    with_kind = [
        i
        for i, d in enumerate(devices)
        if d[f"max_{kind}_channels"] > 0 and (not host_api or apis[d["hostapi"]] == host_api)
    ]
    if choice.strip().isdigit():
        index = int(choice)
        if index not in with_kind:
            raise BenchSkipped(
                T("audio.devices.skip.no_channels", index=index, kind=KIND_TEXT[kind])
            )
        return _endpoint(sd, index, kind)
    if choice:
        matches = [i for i in with_kind if choice.lower() in devices[i]["name"].lower()]
    else:  # the default device of each host API
        defaults = [a[f"default_{kind}_device"] for a in sd.query_hostapis()]
        matches = [i for i in with_kind if i in defaults]
    if not matches:
        kind_text = KIND_TEXT[kind]
        raise BenchSkipped(
            T("audio.devices.skip.not_found", kind=kind_text, choice=choice)
            if choice
            else T("audio.devices.skip.no_default", kind=kind_text)
        )
    best = min(matches, key=lambda i: (_rank(apis[devices[i]["hostapi"]]), i))
    return _endpoint(sd, best, kind)


def outputs(sd: ModuleType) -> list[Output]:
    """The outputs to choose from, each interface once: the ASIO drivers, then what the best other
    host API lists (the lower ones repeat the same interfaces, with cut or other names). Opens
    no stream. Assumption: an endpoint whose name holds the name of an ASIO driver, or the
    reverse, is the same interface; with unlike names both are listed."""
    devices = list(sd.query_devices())
    apis = [a["name"] for a in sd.query_hostapis()]
    by_api: dict[str, list[int]] = {}
    for i, d in enumerate(devices):
        if d["max_output_channels"] > 0:
            by_api.setdefault(apis[d["hostapi"]], []).append(i)
    asio = by_api.pop(ASIO, [])
    system = by_api[min(by_api, key=_rank)] if by_api else []
    drivers = [devices[i]["name"] for i in asio]
    rest = [i for i in system if not any(names.within(devices[i]["name"], n) for n in drivers)]
    return [
        Output(_value(sd, i, devices[i]["name"]), devices[i]["name"], apis[devices[i]["hostapi"]])
        for i in (*asio, *rest)
    ]


def _value(sd: ModuleType, index: int, name: str) -> str | None:
    """A text that names this output and no other: the interface inside "Speakers (…)", which its
    inputs share, or the whole name. Never the index, nor a text that finds the first of two:
    both change when a device is plugged in, and the test would run on another one."""
    inside = name.partition(" (")[2].rpartition(")")[0]
    for text in (inside.strip(), name.strip()):
        if text and _names_only(sd, text, index):
            return text
    return None


def _names_only(sd: ModuleType, text: str, index: int) -> bool:
    devices = list(sd.query_devices())
    same_api = [
        d
        for d in devices
        if d["hostapi"] == devices[index]["hostapi"]
        and d["max_output_channels"] > 0
        and text.lower() in d["name"].lower()
    ]
    try:
        return len(same_api) == 1 and find(sd, text, "output").index == index
    except BenchSkipped:
        return False


def candidate_modes(sd: ModuleType, ep: Endpoint) -> list[Mode]:
    rates = [SAMPLE_RATE]
    if round(ep.default_rate) != SAMPLE_RATE:
        rates.append(round(ep.default_rate))
    modes: list[Mode] = []
    if ep.host_api == WASAPI:
        modes += [
            Mode(T("audio.mode.wasapi_exclusive"), r, sd.WasapiSettings(exclusive=True), True)
            for r in rates
        ]
        modes.append(Mode(T("audio.mode.wasapi_shared"), round(ep.default_rate), None, False))
    else:
        modes += [Mode(ep.host_api, r, None, False) for r in rates]
    return modes


def pick_mode(
    sd: ModuleType, endpoints: list[tuple[Endpoint, str]], channels: int
) -> tuple[Mode, list[UserText]]:
    """First mode all `(endpoint, kind)` accept; returns it and the reasons of the rejected."""
    rejected: list[UserText] = []
    for mode in candidate_modes(sd, endpoints[0][0]):
        try:
            for ep, kind in endpoints:
                check = sd.check_output_settings if kind == "output" else sd.check_input_settings
                check(
                    device=ep.index,
                    samplerate=mode.rate,
                    channels=min(channels, ep.channels),
                    dtype="float32",
                    extra_settings=mode.extra,
                )
        except sd.PortAudioError as exc:
            rejected.append(
                T("audio.devices.rejected_mode", mode=mode.label, rate=mode.rate, error=str(exc))
            )
            continue
        return mode, rejected
    raise BenchSkipped(T("audio.devices.skip.no_mode", rejected=rejected))
