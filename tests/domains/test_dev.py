"""Domain `dev`: tool pins, file-tree helpers, git and compile logic on synthetic inputs."""

from __future__ import annotations

import io
import os
import re
import shutil
import stat
import tarfile
from pathlib import Path

import pytest

from benchsuite.core import registry
from benchsuite.core.files import remove_tree
from benchsuite.core.model import ToolSpec
from benchsuite.domains.dev import fsutil, tools
from benchsuite.domains.dev.compile_c import scaling
from benchsuite.domains.dev.filesystem_tree import compileall_args
from benchsuite.domains.dev.git import _Git, _pass, files_to_edit, git_env
from benchsuite.parameters.dev import COMPILEALL_EXCLUDE, SEARCH_PATTERN

HEX64 = re.compile(r"[0-9a-f]{64}")


def _tgz(path: Path, files: dict[str, bytes]) -> Path:
    with tarfile.open(path, "w:gz") as tf:
        for name, data in files.items():
            info = tarfile.TarInfo(name)
            info.size = len(data)
            tf.addfile(info, io.BytesIO(data))
    return path


def test_domain_registered_with_expected_ids() -> None:
    reg = registry.load()
    assert reg.domain("dev").order == 75
    ids = {b.id for b in reg.benchmarks if b.domain == "dev"}
    assert ids == {"dev.filesystem_tree", "dev.git", "dev.compile_c"}


@pytest.mark.parametrize("spec", tools.TOOLS, ids=lambda s: s.id)
def test_tools_are_pinned(spec: ToolSpec) -> None:
    assert spec.version
    for asset in spec.assets.values():
        assert asset.url.startswith("https://")
        assert HEX64.fullmatch(asset.sha256)
        assert asset.kind in {"zip", "tar.gz", "tar.xz", "file"}


def test_zig_has_assets_for_main_platforms() -> None:
    assert {"windows-x86_64", "linux-x86_64", "darwin-arm64"} <= set(tools.ZIG.assets)
    linux = tools.ZIG.assets["linux-x86_64"]
    assert linux.kind == "tar.xz" and linux.entry.endswith("/zig")


def test_compileall_exclude_skips_only_the_invalid_test_sources() -> None:
    rx = re.compile(COMPILEALL_EXCLUDE)
    for bad in (
        "Lib/test/badsyntax_future3.py",
        "Lib\\test\\tokenizedata\\bad_coding.py",
        "Lib\\lib2to3\\tests\\data\\py2_test_grammar.py",
    ):
        assert rx.search(bad), bad
    for good in ("Lib/os.py", "Lib/test/test_os.py", "Lib/lib2to3/tests/test_main.py"):
        assert not rx.search(good), good
    assert "\\" not in COMPILEALL_EXCLUDE  # the Windows venv launcher mangles backslashes


def test_compileall_args_use_all_cores(tmp_path: Path) -> None:
    args = compileall_args(tmp_path / "Lib")
    assert args[args.index("-j") + 1] == "0"
    assert args[-1] == str(tmp_path / "Lib")
    assert "-I" in args


def test_search_pattern_counts_markers() -> None:
    text = b"# TODO x\nclass FooError(Exception):\n# TODOS not\nFIXME\nclass Foo:\n"
    assert len(re.findall(SEARCH_PATTERN, text)) == 3


def test_tree_helpers(tmp_path: Path) -> None:
    archive = _tgz(
        tmp_path / "t.tgz",
        {"root/a.py": b"# TODO\n", "root/sub/b.txt": b"FIXME FIXME\n", "root/sub/c": b""},
    )
    dest = tmp_path / "x"
    assert fsutil.extract_tgz(archive, dest) == 3
    stats = fsutil.walk_stat(dest / "root")
    assert (stats.files, stats.dirs, stats.bytes) == (3, 1, 19)
    assert fsutil.search_tree(dest / "root", SEARCH_PATTERN) == 3
    locked = dest / "root" / "a.py"
    os.chmod(locked, stat.S_IREAD)
    remove_tree(dest)
    assert not dest.exists()


def test_extract_rejects_path_traversal(tmp_path: Path) -> None:
    archive = _tgz(tmp_path / "evil.tgz", {"../evil.txt": b"x"})
    with pytest.raises(tarfile.TarError):
        fsutil.extract_tgz(archive, tmp_path / "out")
    assert not (tmp_path / "evil.txt").exists()


def test_scaling_pairs_samples() -> None:
    assert scaling([10.0, 12.0], [2.0, 3.0]) == [5.0, 4.0]
    with pytest.raises(ValueError):
        scaling([1.0], [1.0, 2.0])
    with pytest.raises(ValueError):
        scaling([], [])


def test_files_to_edit_is_sorted_and_bounded(tmp_path: Path) -> None:
    for name in ("b.py", "a.py", "sub/c.py", "d.txt"):
        (tmp_path / "Lib" / name).parent.mkdir(parents=True, exist_ok=True)
        (tmp_path / "Lib" / name).write_text("x = 1\n")
    got = files_to_edit(tmp_path, 2)
    assert [p.name for p in got] == ["a.py", "b.py"]
    with pytest.raises(ValueError):
        files_to_edit(tmp_path, 4)


def test_git_env_isolates_global_config_without_touching_os_environ() -> None:
    before = os.environ.get("GIT_CONFIG_GLOBAL")
    env = git_env()
    assert env["GIT_CONFIG_GLOBAL"] == os.devnull
    assert os.environ.get("GIT_CONFIG_GLOBAL") == before


@pytest.mark.hardware
def test_git_pass_on_small_tree(tmp_path: Path) -> None:
    exe = shutil.which("git")
    if exe is None:
        pytest.skip("git not on PATH")
    root = tmp_path / "repo"
    for i in range(20):
        path = root / "Lib" / f"m{i:02d}.py"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(f"VALUE = {i}\n")
    edits = files_to_edit(root, 5)
    git = _Git(exe, root, tmp_path / "raw")
    for _ in range(2):  # the second pass recreates the repository from scratch
        out = _pass(git, root, edits, do_gc=True)
        assert set(out) == {
            "add", "commit", "status", "status_modified", "commit_modified", "checkout", "gc",
        }  # fmt: skip
        assert all(v > 0 for v in out.values())
    assert (root / "Lib" / "m00.py").read_text() == "VALUE = 0\n"  # back on main
    remove_tree(root)
