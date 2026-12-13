"""Parser of the 7-Zip benchmark output (`7z b`), tested on recorded real output."""

from __future__ import annotations

import re
from dataclasses import dataclass

_VERSION = re.compile(r"^7-Zip(?: \(\w+\))? (\S+) \((\w+)\)", re.MULTILINE)
_THREADS = re.compile(r"# Benchmark threads:\s+(\d+)")
_RAM_USAGE = re.compile(r"RAM usage:\s+(\d+) MB")
_FREQ_1T = re.compile(r"^1T CPU Freq \(MHz\):\s*([\d\s]+)$", re.MULTILINE)
_SIDE = r"\s+(\d+)\s+(\d+)\s+(\d+)\s+(\d+)\s*"
_PASS = re.compile(rf"^(\d+):{_SIDE}\|{_SIDE}$", re.MULTILINE)
_AVR = re.compile(rf"^Avr:{_SIDE}\|{_SIDE}$", re.MULTILINE)
_TOT = re.compile(r"^Tot:\s+(?P<usage>\d+)\s+(?P<ru>\d+)\s+(?P<rating>\d+)\s*$", re.MULTILINE)


class SevenZipParseError(ValueError):
    pass


@dataclass(frozen=True)
class Side:
    """One direction (compression or decompression) of one row of the table."""

    speed_kib_s: int
    usage_pct: int
    ru_mips: int  # rating per 100% of one thread's usage
    rating_mips: int


@dataclass(frozen=True)
class Pass:
    dict_log2: int
    compress: Side
    decompress: Side

    @property
    def total_mips(self) -> float:
        """7-Zip's total rating is the mean of the compression and decompression ratings."""
        return (self.compress.rating_mips + self.decompress.rating_mips) / 2


@dataclass(frozen=True)
class BenchOutput:
    version: str
    arch: str
    threads: int
    ram_usage_mb: int | None
    freq_1t_mhz: tuple[int, ...]
    passes: tuple[Pass, ...]
    avg_compress: Side
    avg_decompress: Side
    tot_usage_pct: int
    tot_ru_mips: int
    tot_rating_mips: int


def _side(groups: tuple[str, ...]) -> Side:
    a, b, c, d = (int(g) for g in groups)
    return Side(a, b, c, d)


def _search(pattern: re.Pattern[str], text: str, what: str) -> re.Match[str]:
    match = pattern.search(text)
    if match is None:
        raise SevenZipParseError(f"7-Zip output has no {what}")
    return match


def parse(text: str) -> BenchOutput:
    version = _search(_VERSION, text, "version line")
    threads = _search(_THREADS, text, "'# Benchmark threads' line")
    ram = _RAM_USAGE.search(text)
    freq = _FREQ_1T.search(text)
    passes = tuple(
        Pass(int(m.group(1)), _side(m.groups()[1:5]), _side(m.groups()[5:9]))
        for m in _PASS.finditer(text)
    )
    if not passes:
        raise SevenZipParseError("7-Zip output has no result rows")
    avr = _search(_AVR, text, "'Avr:' row")
    tot = _search(_TOT, text, "'Tot:' row")
    return BenchOutput(
        version=version.group(1),
        arch=version.group(2),
        threads=int(threads.group(1)),
        ram_usage_mb=int(ram.group(1)) if ram else None,
        freq_1t_mhz=tuple(int(v) for v in freq.group(1).split()) if freq else (),
        passes=passes,
        avg_compress=_side(avr.groups()[0:4]),
        avg_decompress=_side(avr.groups()[4:8]),
        tot_usage_pct=int(tot["usage"]),
        tot_ru_mips=int(tot["ru"]),
        tot_rating_mips=int(tot["rating"]),
    )
