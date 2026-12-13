"""Pinned downloads of the `dev` domain and the helpers that locate them."""

from __future__ import annotations

from pathlib import Path

from benchsuite.core.context import Context
from benchsuite.core.model import Asset, ToolSpec

CPYTHON_VERSION = "3.11.18"
ZIG_VERSION = "0.17.1"
SQLITE_VERSION = "3.55.0"
SQLITE_TAG = "3550000"
LUA_VERSION = "5.4.8"

# CPython source tarball; SHA-256 from python.org's release API
# (https://www.python.org/api/v2/downloads/release_file/?release=1172, field sha256_sum).
# 3.11 sources so that `compileall` with any supported interpreter (>= 3.11) parses them.
CPYTHON_SRC = ToolSpec(
    id="cpython-src",
    version=CPYTHON_VERSION,
    homepage="https://www.python.org/downloads/source/",
    license="PSF-2.0",
    assets={
        "any": Asset(
            url=f"https://www.python.org/ftp/python/{CPYTHON_VERSION}/Python-{CPYTHON_VERSION}.tgz",
            sha256="5f62711b12470fd435f83f1451c1b1ef4a179aebc715c716874b0967567d814e",
            size_mb=26.6,
            kind="file",
            entry=f"Python-{CPYTHON_VERSION}.tgz",
        )
    },
)


def _zig_asset(target: str, sha256: str, size_mb: float) -> Asset:
    """Windows builds are zip, the others .tar.xz; both are extracted by core.fetch."""
    name = f"zig-{target}-{ZIG_VERSION}"
    url = f"https://ziglang.org/download/{ZIG_VERSION}/{name}"
    if target.endswith("windows"):
        return Asset(f"{url}.zip", sha256, size_mb, "zip", f"{name}/zig.exe")
    return Asset(f"{url}.tar.xz", sha256, size_mb, "tar.xz", f"{name}/zig")


# Zig (bundled clang + libc headers for every target); url, shasum and size from
# https://ziglang.org/download/index.json, release 0.17.1 (2026-11-02).
ZIG_ID = "zig"
ZIG = ToolSpec(
    id=ZIG_ID,
    version=ZIG_VERSION,
    homepage="https://ziglang.org/",
    license="MIT",
    assets={
        "windows-x86_64": _zig_asset(
            "x86_64-windows",
            "b03f477a1943673e02aca0f570e8030dffd536ce1f45cbc4d3326ec31159562e",
            100.3,
        ),
        "windows-arm64": _zig_asset(
            "aarch64-windows",
            "4789895bdb1e312a2ea73b2a7c0a0cc8d2ab62ba6976e834a7c54cf443377c15",
            96.1,
        ),
        "linux-x86_64": _zig_asset(
            "x86_64-linux", "3581863e3cbcfd0fce0efc682ce7e9e93da96668a977791d356a26d2a7e9b17a", 57.4
        ),
        "linux-arm64": _zig_asset(
            "aarch64-linux",
            "a1546d5646eb184437918d6635ca6b762a0e889eac09cef720ee7a1ed3fe7795",
            53.0,
        ),
        "darwin-arm64": _zig_asset(
            "aarch64-macos",
            "75f1bc7a1e9852f17ec9a0c1895f767c4ec56d46bc8a834920eece1d0359dd8d",
            54.0,
        ),
        "darwin-x86_64": _zig_asset(
            "x86_64-macos", "9af07b20319fbd0c92ee46ad23e81d6a782b1aaea2cfb8dcbff35f1d2c7ddbb7", 59.5
        ),
    },
)

# SQLite amalgamation. sqlite.org publishes SHA3-256 only (download.html: d1ae05ff…b824214, which
# matched); the SHA-256 below was computed on that verified download, 2026-12-13.
SQLITE_AMALGAMATION = ToolSpec(
    id="sqlite-amalgamation",
    version=SQLITE_VERSION,
    homepage="https://sqlite.org/amalgamation.html",
    license="Public domain",
    assets={
        "any": Asset(
            url=f"https://sqlite.org/2026/sqlite-amalgamation-{SQLITE_TAG}.zip",
            sha256="c3408626159420e3096ff78825648787eb92e3e1250ecbae1ea096cfeb1fd782",
            size_mb=3.1,
            kind="zip",
            entry=f"sqlite-amalgamation-{SQLITE_TAG}/sqlite3.c",
        )
    },
)

# Lua sources; SHA-256 from https://www.lua.org/ftp/ (checksum column).
LUA_SRC = ToolSpec(
    id="lua-src",
    version=LUA_VERSION,
    homepage="https://www.lua.org/",
    license="MIT",
    assets={
        "any": Asset(
            url=f"https://www.lua.org/ftp/lua-{LUA_VERSION}.tar.gz",
            sha256="4f18ddae154e793e46eeab727c59ef1c0c0c2b744e7b94219710d76f530629ae",
            size_mb=0.4,
            kind="tar.gz",
            entry=f"lua-{LUA_VERSION}/src",
        )
    },
)

TOOLS = [CPYTHON_SRC, ZIG, SQLITE_AMALGAMATION, LUA_SRC]


def zig_executable(ctx: Context) -> Path:
    """Path of the installed `zig` executable."""
    return ctx.tools.path(ZIG.id)
