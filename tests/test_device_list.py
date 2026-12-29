"""The devices offered by the app and by `bench devices`: each once, with a value that works."""

from __future__ import annotations

import json
from types import SimpleNamespace
from typing import Any

import pytest

from benchsuite import cli, device_list
from benchsuite.core import gpus, volumes
from benchsuite.core.volumes import Backing, Volume
from benchsuite.domains.audio import devices as audio

REALTEK = "Speakers (Realtek(R) Audio)"


def _sd(*found: tuple[str, str] | tuple[str, str, int]) -> Any:
    """A sounddevice with these outputs, as (host API, name[, output channels])."""
    apis = list(dict.fromkeys(f[0] for f in found))
    rows = [
        {
            "name": f[1],
            "hostapi": apis.index(f[0]),
            "max_output_channels": f[2] if len(f) == 3 else 2,
            "max_input_channels": 0,
            "default_samplerate": 48000.0,
        }
        for f in found
    ]
    hosts = [{"name": a, "default_output_device": -1, "default_input_device": -1} for a in apis]
    return SimpleNamespace(
        query_devices=lambda i=None: rows if i is None else rows[i],
        query_hostapis=lambda i=None: hosts if i is None else hosts[i],
    )


# As PortAudio lists them on a laptop (Windows 11, 2026-12-29).
LAPTOP = _sd(
    ("MME", "Microsoft Sound Mapper - Output"),
    ("MME", REALTEK),
    ("Windows DirectSound", "Primary Sound Driver"),
    ("Windows DirectSound", REALTEK),
    ("Windows WASAPI", REALTEK),
    ("Windows WASAPI", "Microphone Array", 0),
    ("Windows WDM-KS", "Speakers 1 (Realtek HD Audio output with SST)"),
    ("Windows WDM-KS", "Headphones 1 (Realtek HD Audio 2nd output with SST)"),
)


def test_one_interface_is_listed_once_whatever_the_host_apis() -> None:
    (only,) = audio.outputs(LAPTOP)
    # The part an input of the same interface has too: the loopback test looks for it.
    assert (only.name, only.host_api, only.value) == (REALTEK, "Windows WASAPI", "Realtek(R) Audio")


def test_asio_is_offered_and_hides_the_windows_name_of_the_same_interface() -> None:
    sd = _sd(
        ("MME", "Speakers (Komplete Audio 6 MK2 (cut"),
        ("ASIO", "Komplete Audio 6"),
        ("Windows WASAPI", "Speakers (Komplete Audio 6)"),
        ("Windows WASAPI", REALTEK),
    )
    assert [(o.host_api, o.name) for o in audio.outputs(sd)] == [
        ("ASIO", "Komplete Audio 6"),
        ("Windows WASAPI", REALTEK),
    ]


@pytest.mark.parametrize(
    "sd",
    [
        LAPTOP,
        _sd(("Windows WASAPI", "Speakers"), ("Windows WASAPI", "Speakers 2"), ("MME", "Speakers")),
        _sd(("Windows WASAPI", "Out (USB)"), ("Windows WASAPI", "Line (USB)")),
        _sd(("Windows WASAPI", "Line 2 (Desk)"), ("ASIO", "Line 2 (Desk) Pro")),
        _sd(("Windows WASAPI", "Out (3)"), ("Windows WASAPI", "4")),
    ],
)
def test_the_value_finds_exactly_that_device(sd: Any) -> None:
    listed = [o for o in audio.outputs(sd) if o.value is not None]
    chosen = [audio.find(sd, o.value, "output") for o in listed]
    assert [(e.name, e.host_api) for e in chosen] == [(o.name, o.host_api) for o in listed]
    assert len({e.index for e in chosen}) == len(listed)


def _pretend(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(gpus, "present", lambda: (SimpleNamespace(name="Radeon 780M"),))
    drives = [
        Volume("C:\\", "win-ssd", "SAMSUNG MZAL41T0", 654819979264, Backing.DISK),
        Volume("G:\\", "Google Drive", "", 654819979264, Backing.NO_DISK),
    ]
    monkeypatch.setattr(volumes, "mounted", lambda: drives)
    monkeypatch.setattr(audio, "load_sounddevice", lambda: LAPTOP)


def test_the_lists_for_the_app(monkeypatch: pytest.MonkeyPatch) -> None:
    _pretend(monkeypatch)
    data = json.loads(json.dumps(device_list.as_dict(device_list.read())))
    assert data["gpus"] == {"found": ["Radeon 780M"], "error": None}
    assert [d["backing"] for d in data["drives"]["found"]] == ["disk", "no_disk"]
    assert data["drives"]["found"][0]["size_gb"] == pytest.approx(654.8, abs=0.1)
    assert data["audio_outputs"]["found"][0]["value"] == "Realtek(R) Audio"


def test_a_list_that_cannot_be_read_says_why_and_spares_the_others(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _pretend(monkeypatch)

    def broken() -> Any:
        raise RuntimeError("driver lost")

    monkeypatch.setattr(gpus, "present", broken)
    data = device_list.as_dict(device_list.read())
    assert data["gpus"]["found"] is None and "driver lost" in data["gpus"]["error"]
    assert data["audio_outputs"]["error"] is None


def test_the_terminal_lists_what_each_option_takes(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    _pretend(monkeypatch)
    assert cli.main(["devices", "--lang", "en"]) == 0
    out = capsys.readouterr().out
    assert "--audio-device" in out and "Realtek(R) Audio" in out
    assert "Google Drive" in out and "no physical disk" in out


@pytest.mark.parametrize(
    ("names", "values"),
    [
        (("USB Codec", "USB Codec"), [None, None]),
        (("Out (USB)", "Line (USB)"), ["Out (USB)", "Line (USB)"]),
        (("Headset Speakers", "Speakers"), ["Headset Speakers", None]),
    ],
)
def test_a_value_never_depends_on_the_order_of_the_devices(
    names: tuple[str, ...], values: list[str | None]
) -> None:
    sd = _sd(*(("Core Audio", name) for name in names))
    assert [o.value for o in audio.outputs(sd)] == values


def test_the_terminal_says_what_cannot_be_chosen_or_is_not_known(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    _pretend(monkeypatch)
    twins = _sd(("Core Audio", "USB Codec"), ("Core Audio", "USB Codec"))
    monkeypatch.setattr(audio, "load_sounddevice", lambda: twins)
    monkeypatch.setattr(volumes, "mounted", lambda: [Volume("U:\\", "", "", 9, Backing.UNKNOWN)])
    assert cli.main(["devices", "--lang", "en"]) == 0
    out = capsys.readouterr().out
    assert "does not tell it apart" in out and "does not say what is behind it" in out
