"""Which GPU, disks and audio interface the tests used, and which ones of the PC they did not.

A PC with two GPUs or three disks has numbers for the tested ones only: without this list a
reader takes them for the whole PC. Names come from the run itself (test facts and the hardware
list). Assumption: two disks of the same model are not told apart.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from typing import Any

from benchsuite.core import names
from benchsuite.core.i18n import T
from benchsuite.core.model import Status
from benchsuite.core.results import RunRecord
from benchsuite.report.blocks import esc, html_table, md_table, tr

VIRTUAL = "virtual"  # in Windows bus types ("File Backed Virtual")


@dataclass(frozen=True)
class Tested:
    kind: str  # texts in devices.<kind> and devices.how.<kind>
    used: tuple[str, ...]
    extra: tuple[str, ...]  # measured, but out of the scores (`--gpu all`)
    unused: tuple[str, ...]


def _unique(found: Iterable[Any]) -> tuple[str, ...]:
    out: list[str] = []
    for name in found:
        if isinstance(name, str) and name and not any(names.same(name, o) for o in out):
            out.append(name)
    return tuple(out)


def _tested(
    kind: str, used: Iterable[Any], present: Iterable[Any], extra: Iterable[Any] = ()
) -> Tested:
    first = _unique(used)
    more = tuple(n for n in _unique(extra) if not any(names.same(n, u) for u in first))
    known = (*first, *more)
    # An audio tool names the endpoint, "Speakers (Realtek Audio)", the system the device.
    match = names.within if kind == "audio" else names.same
    rest = tuple(n for n in _unique(present) if not any(match(n, k) for k in known))
    return Tested(kind, first, more, rest)


def _rows(info: Mapping[str, Any], key: str) -> list[Mapping[str, Any]]:
    value = info.get(key)
    return [v for v in value if isinstance(v, dict)] if isinstance(value, list) else []


def _disks(targets: list[Mapping[str, Any]]) -> list[Any]:
    """Disk models of the tested targets; only some tests read the model, so a target no test
    names keeps its drive letter or folder."""
    models = {t.get("target"): t["disk_model"] for t in targets if t.get("disk_model")}
    return [models.get(t.get("target"), t.get("target")) for t in targets]


def devices(record: RunRecord) -> list[Tested]:
    """One entry per kind of device whose tests ran."""
    infos = [r.info for r in record.results]
    # A further GPU with no measured value was asked for but could not run: not tested.
    extra = [r["gpu"] for i in infos for r in _rows(i, "other_gpus") if r.get("value") is not None]
    storage = [r.info for r in record.results if r.domain == "storage"]
    audio = [r.info.get("device") for r in record.results if r.domain == "audio"]
    machine = record.machine
    kinds = [
        _tested(
            "gpu",
            [i.get("gpu_tested") for i in infos],
            [n for i in infos for n in i.get("gpus_present", ())],
            extra,
        ),
        _tested(
            "disk",
            _disks([t for i in storage for t in _rows(i, "targets")]),
            [
                d.get("model")
                for d in _rows(machine, "disks")
                if VIRTUAL not in str(d.get("bus")).lower()  # a file of WSL or a virtual machine
            ],
        ),
        _tested("audio", audio, [d.get("name") for d in _rows(machine, "audio_devices")]),
    ]
    ran = {r.domain for r in record.results if r.status is Status.OK}
    needs = {"disk": "storage", "audio": "audio"}  # said only when that module was asked for
    return [
        k for k in kinds if (k.used or k.unused) and (k.kind not in needs or needs[k.kind] in ran)
    ]


def _cells(d: Tested) -> list[str]:
    used = list(d.used) or [tr(T(f"devices.none.{d.kind}"))]
    used += [tr(T("devices.extra", name=n)) for n in d.extra]
    return [
        tr(T(f"devices.{d.kind}")),
        ", ".join(used),
        ", ".join(d.unused) or "—",
        tr(T(f"devices.how.{d.kind}")) if d.unused else "",
    ]


def _headers() -> list[str]:
    return [tr(T(f"devices.col.{c}")) for c in ("kind", "used", "unused", "how")]


def section(record: RunRecord) -> str:
    found = devices(record)
    if not found:
        return ""
    rows = [[esc(c) for c in _cells(d)] for d in found]
    title = f'<h2 id="devices">{esc(tr(T("devices.heading")))}</h2>'
    table = html_table([esc(h) for h in _headers()], rows)
    return f'{title}<div class="card scroll">{table}</div>'


def markdown(record: RunRecord) -> list[str]:
    found = devices(record)
    if not found:
        return []
    table = md_table(_headers(), [_cells(d) for d in found])
    return ["", f"## {tr(T('devices.heading'))}", "", table]
