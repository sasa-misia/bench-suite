"""Domain `storage`: drive speed as applications feel it (DiskSpd profiles, SLC-cache cliff,
small-file metadata cost)."""

from benchsuite.core.model import Asset, Benchmark, Level, ToolSpec
from benchsuite.core.registry import DomainInfo
from benchsuite.domains.storage import diskspd, sequential, small_files, sustained
from benchsuite.parameters.storage import (
    DISKSPD_ASSET_MB,
    DOMAIN_ORDER,
    EST_MINUTES_DISKSPD,
    EST_MINUTES_SEQUENTIAL,
    EST_MINUTES_SMALL_FILES,
    EST_MINUTES_SUSTAINED,
)

DOMAIN = DomainInfo(id="storage", order=DOMAIN_ORDER)

_DISKSPD_URL = "https://github.com/microsoft/diskspd/releases/download/v2.3/DiskSpd.ZIP"
# SHA-256 from the GitHub release asset `digest` field (api.github.com, release v2.3).
_DISKSPD_SHA256 = "18609981e8b04b4f645f1fd182ad0541615fe71722de36a9a933c54f747218a3"
_DISKSPD_MB = DISKSPD_ASSET_MB

TOOLS = [
    ToolSpec(
        id="diskspd",
        version="2.3",
        homepage="https://github.com/microsoft/diskspd",
        license="MIT",
        assets={
            "windows-x86_64": Asset(
                _DISKSPD_URL, _DISKSPD_SHA256, _DISKSPD_MB, "zip", "amd64/diskspd.exe"
            ),
            "windows-arm64": Asset(
                _DISKSPD_URL, _DISKSPD_SHA256, _DISKSPD_MB, "zip", "arm64/diskspd.exe"
            ),
        },
    ),
]

WINDOWS = frozenset({"windows"})

BENCHMARKS = [
    Benchmark(
        id="storage.diskspd",
        domain="storage",
        min_level=Level.QUICK,
        run=diskspd.run,
        platforms=WINDOWS,
        tools=("diskspd",),
        est_minutes=EST_MINUTES_DISKSPD,
    ),
    Benchmark(
        id="storage.small_files",
        domain="storage",
        min_level=Level.QUICK,
        run=small_files.run,
        est_minutes=EST_MINUTES_SMALL_FILES,
    ),
    Benchmark(
        id="storage.sequential",
        domain="storage",
        min_level=Level.QUICK,
        run=sequential.run,
        platforms=frozenset({"linux", "darwin"}),
        est_minutes=EST_MINUTES_SEQUENTIAL,
    ),
    Benchmark(
        id="storage.sustained_write",
        domain="storage",
        min_level=Level.STANDARD,
        run=sustained.run,
        platforms=WINDOWS,
        est_minutes=EST_MINUTES_SUSTAINED,
    ),
]
