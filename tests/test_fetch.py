import hashlib
import io
import tarfile
import zipfile
from pathlib import Path

import pytest

from benchsuite.core.fetch import FetchError, ToolStore, extract_tar, extract_zip
from benchsuite.core.model import Asset, ToolSpec
from benchsuite.core.paths import BenchPaths

pytestmark = pytest.mark.usefixtures("demo_catalog")


def test_zip_slip_is_rejected(tmp_path: Path) -> None:
    archive = tmp_path / "evil.zip"
    with zipfile.ZipFile(archive, "w") as zf:
        zf.writestr("../outside.txt", "x")
    with pytest.raises(FetchError):
        extract_zip(archive, tmp_path / "out")
    assert not (tmp_path / "outside.txt").exists()


def test_tar_traversal_is_rejected(tmp_path: Path) -> None:
    archive = tmp_path / "evil.tar.gz"
    with tarfile.open(archive, "w:gz") as tf:
        data = b"x"
        info = tarfile.TarInfo("../outside.txt")
        info.size = len(data)
        tf.addfile(info, io.BytesIO(data))
    with pytest.raises(tarfile.TarError):
        extract_tar(archive, tmp_path / "out")


def _store(tmp_path: Path, sha: str, url: str) -> ToolStore:
    spec = ToolSpec(
        "demo",
        "1.0",
        "https://example.org",
        "MIT",
        {"any": Asset(url, sha, 0.1, "zip", "demo/tool.txt")},
    )
    return ToolStore(BenchPaths(tmp_path / ".bench"), {"demo": spec}, "windows-x86_64")


def _cached_zip(store_root: Path, name: str) -> str:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        zf.writestr("demo/tool.txt", "hello")
    data = buf.getvalue()
    downloads = store_root / ".bench" / "cache" / "downloads"
    downloads.mkdir(parents=True)
    (downloads / f"demo-1.0-{name}").write_bytes(data)
    return hashlib.sha256(data).hexdigest()


def test_install_from_verified_cache_writes_marker(tmp_path: Path) -> None:
    sha = _cached_zip(tmp_path, "demo.zip")
    store = _store(tmp_path, sha, "https://example.org/demo.zip")
    assert store.pending({"demo"})
    path = store.install("demo", lambda _m: None)
    assert path.read_text() == "hello"
    assert store.installed("demo") and not store.pending({"demo"})


def test_path_of_missing_tool_raises(tmp_path: Path) -> None:
    store = _store(tmp_path, "0" * 64, "https://example.org/demo.zip")
    with pytest.raises(FetchError):
        store.path("demo")
    with pytest.raises(FetchError):
        store.spec("nope")
