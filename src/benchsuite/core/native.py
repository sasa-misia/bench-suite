"""Native probes compiled on demand and cached by source hash: C# in `native/windows/` with the
compiler that ships with every Windows (.NET Framework 4.x `csc.exe`); portable C in
`native/portable/` with `zig cc` (Linux, macOS)."""

from __future__ import annotations

import hashlib
import json
import os
import platform
import sys
from pathlib import Path
from typing import Any

from benchsuite.core import proc
from benchsuite.core.model import BenchUnsupported
from benchsuite.core.paths import BenchPaths, repo_root

CSC = Path(r"C:\Windows\Microsoft.NET\Framework64\v4.0.30319\csc.exe")


def source(name: str) -> Path:
    return repo_root() / "native" / "windows" / f"{name}.cs"


def build(name: str, paths: BenchPaths, *, unsafe: bool = True) -> Path:
    """Compile `native/windows/<name>.cs` once per source version and return the .exe path."""
    if not CSC.is_file():
        raise BenchUnsupported(f"C# compiler not found at {CSC} (.NET Framework 4.x missing)")
    src = source(name)
    digest = hashlib.sha256(src.read_bytes()).hexdigest()[:12]
    out_dir = paths.tools / "native" / digest
    exe = out_dir / f"{name}.exe"
    if exe.is_file():
        return exe
    out_dir.mkdir(parents=True, exist_ok=True)
    flags = ["/nologo", "/platform:x64", "/optimize+", f"/out:{exe}"]
    if unsafe:
        flags.append("/unsafe")
    proc.run([CSC, *flags, src], log_to=out_dir / f"{name}.build.log")
    return exe


def run_json(exe: Path, args: list[str], *, timeout_s: float, log_to: Path | None) -> Any:
    """Run a probe whose whole stdout is one JSON document."""
    result = proc.run([exe, *args], timeout_s=timeout_s, log_to=log_to)
    try:
        return json.loads(result.stdout)
    except json.JSONDecodeError as exc:
        raise proc.ProcessError(f"{exe.name} printed invalid JSON: {exc}") from exc


def portable_source(name: str) -> Path:
    return repo_root() / "native" / "portable" / f"{name}.c"


def build_c(name: str, paths: BenchPaths, zig: Path, *, log_dir: Path) -> Path:
    """Compile `native/portable/<name>.c` with `zig cc -O2` once per source version."""
    src = portable_source(name)
    digest = hashlib.sha256(src.read_bytes()).hexdigest()[:12]
    out_dir = paths.tools / "native-c" / f"{sys.platform}-{platform.machine()}" / digest
    exe = out_dir / (f"{name}.exe" if os.name == "nt" else name)
    if exe.is_file():
        return exe
    out_dir.mkdir(parents=True, exist_ok=True)
    env = {
        **os.environ,
        "ZIG_GLOBAL_CACHE_DIR": str(paths.root / "cache" / "zig"),
        "ZIG_LOCAL_CACHE_DIR": str(paths.root / "cache" / "zig-local"),
    }
    proc.run(
        [zig, "cc", "-O2", "-o", exe, src, "-lm", "-lpthread"],
        env=env,
        log_to=log_dir / f"{name}.build.log",
    )
    return exe
