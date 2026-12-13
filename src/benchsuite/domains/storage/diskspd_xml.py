"""Parser of DiskSpd `-Rxml` output (pure: text in, numbers out; tested on recorded output)."""

from __future__ import annotations

import xml.etree.ElementTree as ET
from dataclasses import dataclass

from benchsuite.parameters.storage import MB


class DiskSpdParseError(ValueError):
    pass


@dataclass(frozen=True)
class DiskSpdResult:
    seconds: float
    read_bytes: int
    write_bytes: int
    read_ios: int
    write_ios: int
    avg_latency_ms: float | None  # over all I/Os (needs -L)
    percentiles_ms: dict[float, float]  # total latency by percentile (needs -L)

    @property
    def mb_s(self) -> float:
        return (self.read_bytes + self.write_bytes) / self.seconds / MB

    @property
    def iops(self) -> float:
        return (self.read_ios + self.write_ios) / self.seconds


def _float(node: ET.Element, path: str) -> float:
    text = node.findtext(path)
    if text is None:
        raise DiskSpdParseError(f"missing <{path}> in DiskSpd XML")
    return float(text)


def parse(text: str) -> DiskSpdResult:
    start = text.find("<Results")
    end = text.rfind("</Results>")
    if start < 0 or end < 0:
        raise DiskSpdParseError("no <Results> document in DiskSpd output")
    try:
        root = ET.fromstring(text[start : end + len("</Results>")])
    except ET.ParseError as exc:
        raise DiskSpdParseError(f"invalid DiskSpd XML: {exc}") from exc
    span = root.find("TimeSpan")
    if span is None:
        raise DiskSpdParseError("missing <TimeSpan> results in DiskSpd XML")
    seconds = _float(span, "TestTimeSeconds")
    if seconds <= 0:
        raise DiskSpdParseError(f"DiskSpd test time is {seconds}")
    totals = {"ReadBytes": 0, "WriteBytes": 0, "ReadCount": 0, "WriteCount": 0}
    targets = span.findall("Thread/Target")
    if not targets:
        raise DiskSpdParseError("no <Thread>/<Target> results in DiskSpd XML")
    for target in targets:
        for name in totals:
            totals[name] += int(_float(target, name))
    latency = span.find("Latency")
    avg: float | None = None
    pcts: dict[float, float] = {}
    if latency is not None:
        avg_text = latency.findtext("AverageTotalMilliseconds")
        avg = float(avg_text) if avg_text is not None else None
        for bucket in latency.findall("Bucket"):
            pct = bucket.findtext("Percentile")
            value = bucket.findtext("TotalMilliseconds")
            if pct is not None and value is not None:
                pcts[float(pct)] = float(value)
    return DiskSpdResult(
        seconds=seconds,
        read_bytes=totals["ReadBytes"],
        write_bytes=totals["WriteBytes"],
        read_ios=totals["ReadCount"],
        write_ios=totals["WriteCount"],
        avg_latency_ms=avg,
        percentiles_ms=pcts,
    )
