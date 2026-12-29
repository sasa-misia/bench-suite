"""Native probes compiled on demand and cached by source hash: C# in `native/windows/` with the
compiler that ships with every Windows (.NET Framework 4.x `csc.exe`); portable C in
`native/portable/` with `zig cc` (every system)."""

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
from benchsuite.core.scheduling import Priority

CSC = Path(r"C:\Windows\Microsoft.NET\Framework64\v4.0.30319\csc.exe")


def source(name: str) -> Path:
    return repo_root() / "native" / "windows" / f"{name}.cs"


def build(name: str, paths: BenchPaths) -> Path:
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
    flags = ["/nologo", "/platform:x64", "/optimize+", "/unsafe", f"/out:{exe}"]
    proc.run([CSC, *flags, src], log_to=out_dir / f"{name}.build.log")
    return exe


def run_json(
    exe: Path,
    args: list[str],
    *,
    timeout_s: float,
    log_to: Path | None,
    priority: Priority = Priority.NORMAL,
) -> Any:
    """Run a probe whose whole stdout is one JSON document."""
    result = proc.run([exe, *args], timeout_s=timeout_s, log_to=log_to, priority=priority)
    try:
        return json.loads(result.stdout)
    except json.JSONDecodeError as exc:
        raise proc.ProcessError(f"{exe.name} printed invalid JSON: {exc}") from exc


def c_source(name: str) -> Path:
    """`native/portable/<name>.c` (every system) or `native/windows/<name>.c` (Windows only)."""
    native = repo_root() / "native"
    portable = native / "portable" / f"{name}.c"
    return portable if portable.is_file() else native / "windows" / f"{name}.c"


# Machine names reported by `platform.machine()` -> zig's architecture names.
ZIG_ARCH = {"amd64": "x86_64", "x86_64": "x86_64", "arm64": "aarch64", "aarch64": "aarch64"}
ZIG_OS = {"win32": "windows-gnu", "linux": "linux-gnu", "darwin": "macos"}


def zig_target(system: str = sys.platform, machine: str = platform.machine()) -> str:
    """The explicit zig target of this system. Without one zig compiles for the CPU of the PC that
    builds, so a probe's code (FMA or not, vector width) would differ between PCs, and a `.bench`
    carried to an older PC could hold an exe it cannot run. An explicit target means zig's
    baseline CPU of that architecture: the same instructions on every PC."""
    arch, os_name = ZIG_ARCH.get(machine.lower()), ZIG_OS.get(system)
    if arch is None or os_name is None:
        raise BenchUnsupported(f"no zig target for {system} on {machine}")
    return f"{arch}-{os_name}"


def c_flags() -> list[str]:
    """Compiler flags of every portable probe. -ffp-contract=off: no fused multiply-add where
    the source has a multiply and an add, so the arithmetic is the same on every CPU."""
    return ["-target", zig_target(), "-O2", "-ffp-contract=off"]


def c_digest(name: str) -> str:
    """Hash of `<name>.c`, its `<name>_*.h` headers (in name order) and the compiler flags."""
    src = c_source(name)
    h = hashlib.sha256(" ".join(c_flags()).encode())
    for path in [src, *sorted(src.parent.glob(f"{name}_*.h"))]:
        h.update(path.name.encode())
        h.update(path.read_bytes())
    return h.hexdigest()[:12]


def build_c(
    name: str,
    paths: BenchPaths,
    zig: Path,
    *,
    log_dir: Path,
    libs: tuple[str, ...] = (),
    exe_name: str = "",
) -> Path:
    """Compile `c_source(name)` with `zig cc` and `c_flags()` once per source version (the .c,
    the `<name>_*.h` headers it includes and the flags: any change rebuilds it). `libs`: extra
    system libraries, e.g. ("advapi32",). `exe_name`: the file name to give the program, when
    the user sees it (the Windows administrator prompt shows it for an unsigned program)."""
    src = c_source(name)
    digest = c_digest(name)
    out_dir = paths.tools / "native-c" / f"{sys.platform}-{platform.machine()}" / digest
    stem = exe_name or name
    exe = out_dir / (f"{stem}.exe" if os.name == "nt" else stem)
    if exe.is_file():
        return exe
    out_dir.mkdir(parents=True, exist_ok=True)
    env = {
        **os.environ,
        "ZIG_GLOBAL_CACHE_DIR": str(paths.root / "cache" / "zig"),
        "ZIG_LOCAL_CACHE_DIR": str(paths.root / "cache" / "zig-local"),
    }
    proc.run(
        [zig, "cc", *c_flags(), "-o", exe, src, "-lm", "-lpthread", *(f"-l{lib}" for lib in libs)],
        env=env,
        log_to=log_dir / f"{name}.build.log",
    )
    return exe
