"""Work done by each process of cpu.compress. Top-level functions so `spawn` workers can import
them; the corpus is built inside each process (deterministic) instead of being pickled."""

from __future__ import annotations

import lzma
import zlib
from dataclasses import dataclass

from benchsuite.domains.cpu import corpus

OPS = ("zlib_compress", "zlib_decompress", "lzma_compress", "lzma_decompress")


@dataclass(frozen=True)
class Settings:
    zlib_bytes: int
    lzma_bytes: int
    zlib_level: int
    lzma_preset: int
    decompress_repeats: int
    seed: int


@dataclass(frozen=True)
class Data:
    settings: Settings
    zlib_plain: bytes
    zlib_packed: bytes
    lzma_plain: bytes
    lzma_packed: bytes


_DATA: list[Data] = []  # one per process, set by `prepare`


def prepare(settings: Settings) -> Data:
    """Build the corpora and their compressed forms; store them for `work` in this process."""
    zlib_plain = corpus.build(settings.zlib_bytes, settings.seed)
    lzma_plain = corpus.build(settings.lzma_bytes, settings.seed)  # same mix, smaller
    data = Data(
        settings,
        zlib_plain,
        zlib.compress(zlib_plain, settings.zlib_level),
        lzma_plain,
        lzma.compress(lzma_plain, preset=settings.lzma_preset),
    )
    _DATA.clear()
    _DATA.append(data)
    return data


def init_worker(settings: Settings) -> None:
    prepare(settings)


def work(op: str) -> int:
    """Run one operation on this process's corpus; return the uncompressed bytes processed."""
    if not _DATA:
        raise RuntimeError("compress worker used before prepare()")
    d = _DATA[0]
    s = d.settings
    if op == "zlib_compress":
        zlib.compress(d.zlib_plain, s.zlib_level)
        return len(d.zlib_plain)
    if op == "zlib_decompress":
        for _ in range(s.decompress_repeats):
            zlib.decompress(d.zlib_packed)
        return len(d.zlib_plain) * s.decompress_repeats
    if op == "lzma_compress":
        lzma.compress(d.lzma_plain, preset=s.lzma_preset)
        return len(d.lzma_plain)
    if op == "lzma_decompress":
        for _ in range(s.decompress_repeats):
            lzma.decompress(d.lzma_packed)
        return len(d.lzma_plain) * s.decompress_repeats
    raise ValueError(f"unknown compression operation {op!r}")
