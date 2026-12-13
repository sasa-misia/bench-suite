"""External tools of the `render` domain, pinned by version and SHA-256."""

from __future__ import annotations

from benchsuite.core.model import Asset, ToolSpec

FFMPEG_ID = "ffmpeg"
LAUNCHER_ID = "blender-benchmark-launcher"

# BtbN FFmpeg-Builds (now FFmpeg-Builds/FFmpeg-Builds), month-end autobuild of 2026-11-30, which
# the project keeps long-term (month-end builds back to 2025-01 are still published), FFmpeg
# 9.1 release branch, GPL shared build: libx264, libx265, libsvtav1, NVENC, AMF, QSV (oneVPL).
# SHA-256 = the GitHub release asset `digest`. Linux: the static GPL builds of the same tag
# (.tar.xz). macOS: BtbN publishes none, so the static FFmpeg 9.1 release builds of Martin Riedl
# (ffmpeg.martin-riedl.de, with libx264/libx265/libsvtav1/VideoToolbox; SHA-256 from the site's
# .sha256 files, checked 2026-12-13) are used: same FFmpeg release, different builder (the run
# records the ffmpeg version line).
_FFMPEG_TAG = "autobuild-2026-11-30-12-45"
_FFMPEG_NAME = "ffmpeg-n9.1-7-gb19b76de55-win64-gpl-shared-9.1"
FFMPEG = ToolSpec(
    id=FFMPEG_ID,
    version="n9.1-7-gb19b76de55",
    homepage="https://github.com/BtbN/FFmpeg-Builds",
    license="GPL-3.0",
    assets={
        "windows-x86_64": Asset(
            url="https://github.com/FFmpeg-Builds/FFmpeg-Builds/releases/download/"
            f"{_FFMPEG_TAG}/{_FFMPEG_NAME}.zip",
            sha256="65b78c3dd8e2885e1ac98f8ff39ae04fde4d88e9373fe30f24b87a4644ff3df4",
            size_mb=92.2,
            kind="zip",
            entry=f"{_FFMPEG_NAME}/bin/ffmpeg.exe",
        ),
        "linux-x86_64": Asset(
            url="https://github.com/FFmpeg-Builds/FFmpeg-Builds/releases/download/"
            f"{_FFMPEG_TAG}/ffmpeg-n9.1-7-gb19b76de55-linux64-gpl-9.1.tar.xz",
            sha256="1baa4ab43583a6c9882e7c7e61ed3bf16f8f09254c9a4265d616c30fe1fdf173",
            size_mb=64.5,
            kind="tar.xz",
            entry="ffmpeg-n9.1-7-gb19b76de55-linux64-gpl-9.1/bin/ffmpeg",
        ),
        "linux-arm64": Asset(
            url="https://github.com/FFmpeg-Builds/FFmpeg-Builds/releases/download/"
            f"{_FFMPEG_TAG}/ffmpeg-n9.1-7-gb19b76de55-linuxarm64-gpl-9.1.tar.xz",
            sha256="4d1269102e02fc809d6564c8c914b955e8210c7cda4a0ae6abaa8601a6388c0f",
            size_mb=54.5,
            kind="tar.xz",
            entry="ffmpeg-n9.1-7-gb19b76de55-linuxarm64-gpl-9.1/bin/ffmpeg",
        ),
        "darwin-arm64": Asset(
            url="https://ffmpeg.martin-riedl.de/download/macos/arm64/1795207104_9.1/ffmpeg.zip",
            sha256="1f66e9a690a7f1c9e60b012379f8869c11818d1797f45b21dbb2f2564ba61ae1",
            size_mb=28.6,
            kind="zip",
            entry="ffmpeg",
        ),
        "darwin-x86_64": Asset(
            url="https://ffmpeg.martin-riedl.de/download/macos/amd64/1795212433_9.1/ffmpeg.zip",
            sha256="35b3d82cccc2c1d644d49d15f5e57eb913a08ef68f798042c90eecec62c51f1e",
            size_mb=34.1,
            kind="zip",
            entry="ffmpeg",
        ),
    },
)

# Blender Open Data benchmark launcher CLI 3.3.0. download.blender.org publishes no checksum
# file for the launcher: the SHA-256 below were computed on the files downloaded 2026-12-13.
# The macOS binary is universal (Mach-O fat: x86_64 + arm64). The launcher itself downloads
# Blender (~400 MB) and the scenes (~500 MB) into its cache: see blender.py.
_LAUNCHER_BASE = "https://download.blender.org/release/BlenderBenchmark2.0/launcher/"
_MAC_LAUNCHER = Asset(
    url=f"{_LAUNCHER_BASE}benchmark-launcher-cli-3.3.0-macos.zip",
    sha256="74bf338abe8e2a8153a29daa837249eef450eda13e5361da6fe828fdfc892b3b",
    size_mb=15.9,
    kind="zip",
    entry="benchmark-launcher-cli",
)
LAUNCHER = ToolSpec(
    id=LAUNCHER_ID,
    version="3.3.0",
    homepage="https://opendata.blender.org",
    license="GPL-3.0",
    assets={
        "windows-x86_64": Asset(
            url=f"{_LAUNCHER_BASE}benchmark-launcher-cli-3.3.0-windows.zip",
            sha256="3f00bb68915800f14ddad6877083544aa25c56aac252b77b161bf7962ee67dde",
            size_mb=7.8,
            kind="zip",
            entry="benchmark-launcher-cli.exe",
        ),
        "linux-x86_64": Asset(
            url=f"{_LAUNCHER_BASE}benchmark-launcher-cli-3.3.0-linux.tar.gz",
            sha256="a15e062179e7bf5cd20d58081f3c84cf87d56df3f596ffb0a11383638139324a",
            size_mb=7.8,
            kind="tar.gz",
            entry="benchmark-launcher-cli",
        ),
        "darwin-arm64": _MAC_LAUNCHER,
        "darwin-x86_64": _MAC_LAUNCHER,
    },
)
