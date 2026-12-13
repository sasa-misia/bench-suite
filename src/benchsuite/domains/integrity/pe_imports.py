"""Names of the libraries a Windows program needs to start (its PE import table).

The file is only read, never loaded or run. Damaged files raise PeError.
"""

from __future__ import annotations

import mmap
import struct
from dataclasses import dataclass
from pathlib import Path

from benchsuite.parameters.integrity import (
    PE32_PLUS,
    PE_IMPORT_BYTES,
    PE_IMPORT_DIRECTORY_OFFSET,
    PE_IMPORT_NAME_FIELD,
    PE_MAX_LIBRARIES,
    PE_MAX_NAME_BYTES,
    PE_OPTIONAL_HEADER_OFFSET,
    PE_OPTIONAL_SIZE_OFFSET,
    PE_POINTER_OFFSET,
    PE_SECTION_BYTES,
    PE_SECTION_COUNT_OFFSET,
    PE_SECTION_FIELDS_OFFSET,
)


PE_SIGNATURE = b"PE\0\0"


class PeError(ValueError):
    pass


@dataclass(frozen=True)
class Imports:
    is_64bit: bool
    libraries: tuple[str, ...]  # lower case


def read(path: Path) -> Imports:
    try:
        with path.open("rb") as fh, mmap.mmap(fh.fileno(), 0, access=mmap.ACCESS_READ) as data:
            return parse(data)
    except (struct.error, IndexError, ValueError) as exc:
        raise PeError(f"{path}: not a readable program file ({exc})") from exc


def parse(data: bytes | mmap.mmap) -> Imports:
    if data[:2] != b"MZ":
        raise PeError("no MZ header")
    (pe,) = struct.unpack_from("<I", data, PE_POINTER_OFFSET)
    if data[pe : pe + len(PE_SIGNATURE)] != PE_SIGNATURE:
        raise PeError("no PE header")
    (sections,) = struct.unpack_from("<H", data, pe + PE_SECTION_COUNT_OFFSET)
    (optional_size,) = struct.unpack_from("<H", data, pe + PE_OPTIONAL_SIZE_OFFSET)
    optional = pe + PE_OPTIONAL_HEADER_OFFSET
    (magic,) = struct.unpack_from("<H", data, optional)
    if magic not in PE_IMPORT_DIRECTORY_OFFSET:
        raise PeError(f"unknown optional header {magic:#x}")
    (table,) = struct.unpack_from("<I", data, optional + PE_IMPORT_DIRECTORY_OFFSET[magic])
    if not table:
        return Imports(magic == PE32_PLUS, ())
    ranges = []
    for i in range(sections):
        header = optional + optional_size + i * PE_SECTION_BYTES + PE_SECTION_FIELDS_OFFSET
        size, rva, raw_size, raw = struct.unpack_from("<IIII", data, header)
        ranges.append((rva, max(size, raw_size), raw))

    def offset(rva: int) -> int:
        for start, size, raw in ranges:
            if start <= rva < start + size:
                return int(raw + rva - start)
        raise PeError(f"address {rva:#x} outside every section")

    names = []
    at = offset(table)
    for _ in range(PE_MAX_LIBRARIES):
        fields = struct.unpack_from("<IIIII", data, at)
        if not any(fields):
            break
        start = offset(fields[PE_IMPORT_NAME_FIELD])
        end = data.find(b"\0", start, start + PE_MAX_NAME_BYTES)
        if end < 0:
            raise PeError("library name without an end")
        names.append(data[start:end].decode("ascii").lower())
        at += PE_IMPORT_BYTES
    return Imports(magic == PE32_PLUS, tuple(dict.fromkeys(names)))
