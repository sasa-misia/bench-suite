"""Builds the desktop app (`native/app`, Rust + Slint) into one exe that carries the whole
project: `.bench/venv/Scripts/python scripts/build_app.py [--check | --debug | --pages FOLDER]`.
`--pages` draws every page of the window in a folder, to look at after a change of the look.

Everything stays in `.bench/`: a pinned Rust toolchain (about 130 MB, SHA-256 checked), the crates
(pinned with their checksums by `Cargo.lock`) and the build. The exe goes to `dist/`, with
the licences of its crates (`scripts/licenses.py`; also inside the exe). Windows
x86-64 only for now: on other systems the app's source is portable but this script is not.
"""

from __future__ import annotations

import hashlib
import os
import shutil
import subprocess
import sys
import tarfile
from pathlib import Path

from licenses import third_party

from benchsuite.core import i18n, platform
from benchsuite.core.fetch import FetchError, ToolStore, download, sha256_of
from benchsuite.core.files import remove_tree
from benchsuite.core.i18n import UserText, render
from benchsuite.core.paths import BenchPaths, repo_root
from benchsuite.domains.dev.tools import ZIG, ZIG_ID

RUST_VERSION = "1.100.1"
RUST_HOST = "x86_64-pc-windows-gnullvm"  # links without Visual Studio: rust-mingw + rust-lld
# Source: https://static.rust-lang.org/dist/<name>.tar.xz and its .sha256, read 2026-12-22.
RUST_COMPONENTS = {
    "rustc": "e50918a280ca25e47a72db6c696b9f84af2c70343b764d59deca9d5847d051ac",
    "rust-std": "3bb7db0c0ccd10dd6f4c4f15929d0a0f7552e6972a3957121c3252d69369d3d7",
    "cargo": "69416f0b99f31caab3b0456a220bb53b1375aef2cfb98f4f21c8bda5260e70cf",
    "rust-mingw": "a63c7279ce292c600744bbfac11c108e9f8712bf4c7e24f671cd56826bae3488",
}
APP = repo_root() / "native" / "app"
PAGES = "--pages"
# Windows libraries some crates link by name and rust-mingw does not have. Zig (a pinned tool of
# the suite) has their definitions, and the resource compiler for the icon.
IMPORT_LIBRARIES = ("advapi32", "gdi32", "shell32")
# What the exe carries: the files git tracks, without what only developers need.
DEVELOPERS = (".agents/", ".claude/", ".git", "AGENTS.md", "CLAUDE.md")
NOT_BUNDLED = ("tests/", "scripts/", "native/app/", "docs/agents/", *DEVELOPERS)


# The official notices of the standard library, which is inside every Rust program.
RUST_NOTICES = "share/doc/rust/COPYRIGHT-library.html"


def say(text: UserText) -> None:
    print(render(text), flush=True)


def rust(paths: BenchPaths) -> Path:
    """The toolchain's folder, downloaded and joined into one tree when missing."""
    home = paths.tools / "rust" / RUST_VERSION / platform.current().key
    marker = home / ".complete"
    if marker.is_file() and (home / RUST_NOTICES).is_file():
        return home
    remove_tree(home)
    paths.downloads.mkdir(parents=True, exist_ok=True)
    for name, expected in RUST_COMPONENTS.items():
        full = f"{name}-{RUST_VERSION}-{RUST_HOST}"
        archive = paths.downloads / f"{full}.tar.xz"
        if not (archive.is_file() and sha256_of(archive) == expected):
            download(f"https://static.rust-lang.org/dist/{full}.tar.xz", archive, say, name)
        if (got := sha256_of(archive)) != expected:
            archive.unlink()
            raise FetchError(f"checksum mismatch for {full}: expected {expected}, got {got}")
        unpack(archive, home)
        archive.unlink()
    marker.write_text(RUST_VERSION, encoding="utf-8")
    return home


def unpack(archive: Path, home: Path) -> None:
    """`<package>/<component>/{bin,lib,…}` straight into `home/{bin,lib,…}`: with the two folders
    in between, the paths are longer than the 260 characters Windows allows."""
    with tarfile.open(archive, "r:xz") as tf:
        wanted = []
        for member in tf:
            parts = member.name.split("/", 2)
            if len(parts) == 3 and parts[2].startswith(("bin/", "lib/", "libexec/", RUST_NOTICES)):
                wanted.append(member.replace(name=parts[2], deep=False))
        tf.extractall(home, members=wanted, filter="data")  # no path outside, no devices


def _files(*which: str) -> list[str]:
    listed = subprocess.run(
        ["git", "ls-files", "-z", *which],
        cwd=repo_root(),
        capture_output=True,
        check=True,
        text=True,
        encoding="utf-8",
    ).stdout.split("\0")
    return sorted(n for n in listed if n and not n.startswith(NOT_BUNDLED))


def bundle(out: Path, licences: list[Path]) -> None:
    """Rust source with every project file inside: (path, bytes), and a stamp of their content."""
    names = _files("--cached")
    if new := _files("--others", "--exclude-standard"):
        print(f"NOT in the exe, git does not track them: {', '.join(new)}")
    digest = hashlib.sha256()
    lines = []
    for name, path in [*((n, repo_root() / n) for n in names), *((f.name, f) for f in licences)]:
        digest.update(name.encode() + b"\0" + path.read_bytes())
        lines.append(f'    ("{name}", include_bytes!(r"{path}")),')
    text = (
        f'pub const STAMP: &str = "{digest.hexdigest()}";\n'
        "pub const FILES: &[(&str, &[u8])] = &[\n" + "\n".join(lines) + "\n];\n"
    )
    if not out.is_file() or out.read_text(encoding="utf-8") != text:
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(text, encoding="utf-8")


def zig_parts(paths: BenchPaths, out: Path) -> None:
    """The import libraries and the icon (`icon.res`), as linker inputs in `out`."""
    store = ToolStore(paths, {ZIG_ID: ZIG}, platform.current().key)
    zig = store.install(ZIG_ID, say)
    definitions = zig.parent / "lib" / "libc" / "mingw"
    temp = dict.fromkeys(("TEMP", "TMP"), str(out))
    env = {
        **os.environ,
        **temp,
        **{f"ZIG_{k}_CACHE_DIR": str(out / "zig") for k in ("GLOBAL", "LOCAL")},
    }

    def run(*args: str | Path) -> None:
        subprocess.run([str(zig), *map(str, args)], cwd=out, env=env, check=True)

    out.mkdir(parents=True, exist_ok=True)
    for name in IMPORT_LIBRARIES:
        source = definitions / "lib-common" / f"{name}.def"
        if not source.is_file():  # a template for several processors
            include = f"-I{definitions / 'def-include'}"
            template = source.with_suffix(".def.in")
            source = out / f"{name}.def"
            target = ("-target", "x86_64-windows-gnu")
            run("cc", *target, "-E", "-P", include, "-x", "c", template, "-o", source)
        run("dlltool", "-m", "i386:x86-64", "-d", source, "-l", f"lib{name}.a")
    shutil.copy2(APP / "icon.ico", out / "icon.ico")
    (out / "icon.rc").write_text('1 ICON "icon.ico"\n', encoding="utf-8")
    run("rc", "icon.rc", "icon.res")


def engine_answers(folder: Path) -> Path:
    """What the pages of the app show of this PC, for `--pages`."""
    folder.mkdir(parents=True, exist_ok=True)
    asked = {f"list-{lang}": ["list", "--json", "--lang", lang] for lang in i18n.SUPPORTED}
    for name, args in {**asked, "devices": ["devices", "--json"]}.items():
        answer = subprocess.run(
            [sys.executable, "-m", "benchsuite", *args], capture_output=True, check=True
        )
        (folder / f"{name}.json").write_bytes(answer.stdout)
    return folder


def main(argv: list[str]) -> int:
    if platform.current().key != "windows-x86_64":
        print("the app is built on Windows x86-64 only")
        return 2
    paths = BenchPaths.default()
    home = rust(paths)
    build = paths.root / "cache" / "app-build"
    generated = build / "bundle.rs"
    link = build / "link"
    zig_parts(paths, link)
    temp = build / "tmp"
    temp.mkdir(parents=True, exist_ok=True)
    env = {
        **os.environ,
        **dict.fromkeys(("TEMP", "TMP"), str(temp)),  # rustc, the linker, the app's tests
        "PATH": f"{home / 'bin'}{os.pathsep}{os.environ['PATH']}",
        "CARGO_HOME": str(paths.root / "cache" / "cargo"),
        "CARGO_TARGET_DIR": str(build),
        "CARGO_TARGET_X86_64_PC_WINDOWS_GNULLVM_LINKER": "rust-lld",
        # Else the exe carries this PC's folders, user name included, in every panic message.
        "CARGO_ENCODED_RUSTFLAGS": f"--remap-path-prefix={repo_root()}=bench-suite",
        "BENCH_BUNDLE": str(generated),
        "BENCH_LINK": str(link),
    }
    kinds = {"--check": ["test"], "--debug": ["build"], PAGES: ["test"]}
    command = kinds.get(argv[0], []) if argv else ["build", "--release"]
    if not command or len(argv) > 1 + (argv[:1] == [PAGES]) or argv == [PAGES]:
        print(f"unknown option: {' '.join(argv)} (one of {', '.join(kinds)}, or none)")
        return 2
    cargo = str(home / "bin" / "cargo.exe")
    licences = build / "THIRD_PARTY_LICENSES.txt"
    licences.write_text(third_party(cargo, env, RUST_HOST), encoding="utf-8", newline="\n")
    rust_licences = build / "RUST_STANDARD_LIBRARY_LICENSES.html"
    shutil.copy2(home / RUST_NOTICES, rust_licences)
    bundle(generated, [licences, rust_licences])
    only: list[str] = []
    if argv[:1] == [PAGES]:
        env["BENCH_PAGES"] = str(engine_answers(Path(argv[1]).resolve()))
        only = ["every_page", "--", "--ignored"]
    done = subprocess.run([cargo, *command, "--locked", *only], cwd=APP, env=env, check=False)
    if done.returncode or command == ["test"]:
        return done.returncode
    exe = repo_root() / "dist" / "bench-suite.exe"
    exe.parent.mkdir(exist_ok=True)
    built = build / ("release" if "--release" in command else "debug") / "bench-suite.exe"
    if "--release" in command and str(Path.home()).encode() in built.read_bytes():
        print(f"{built} contains the path of this user's folder: not published")
        return 1
    shutil.copy2(built, exe)
    for notices in (licences, rust_licences):
        shutil.copy2(notices, exe.parent)
    print(f"{exe}  {exe.stat().st_size / 1e6:.1f} MB")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
