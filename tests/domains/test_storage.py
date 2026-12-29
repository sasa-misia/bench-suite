"""Storage domain: DiskSpd XML parser on recorded output, cliff detection, targets, small files."""

from __future__ import annotations

import dataclasses
import sys
from pathlib import Path

import pytest

from benchsuite.core import volumes
from benchsuite.core.context import Options
from benchsuite.core.model import BenchSkipped, Better, Level, Metric, Severity
from benchsuite.domains.storage import diskspd, sequential, small_files, sustained, targets
from benchsuite.domains.storage.diskspd_xml import DiskSpdParseError, parse
from tests.helpers import make_context

SAMPLES = Path(__file__).parent / "samples"


def test_parse_random_read_sample() -> None:
    result = parse((SAMPLES / "diskspd_rnd4k_q1t1_read.xml").read_text(encoding="utf-8"))
    assert result.seconds == pytest.approx(2.01)
    assert result.write_bytes == 0
    assert result.read_bytes == result.read_ios * 4096
    assert result.iops == pytest.approx(result.read_ios / 2.01)
    assert result.avg_latency_ms is not None and result.avg_latency_ms > 0
    assert 99.0 in result.percentiles_ms and 99.9 in result.percentiles_ms
    assert result.percentiles_ms[99.9] >= result.percentiles_ms[99.0]


def test_parse_sequential_write_sample() -> None:
    result = parse((SAMPLES / "diskspd_seq1m_q8t1_write.xml").read_text(encoding="utf-8"))
    assert result.read_bytes == 0
    assert result.write_bytes == 2039480320
    assert result.mb_s == pytest.approx(2039480320 / 2.01 / 1e6)


def test_parse_ignores_warnings_around_xml() -> None:
    text = (SAMPLES / "diskspd_rnd4k_q1t1_read.xml").read_text(encoding="utf-8")
    assert parse("WARNING: something\n" + text + "\n").read_ios > 0


def test_parse_rejects_garbage() -> None:
    with pytest.raises(DiskSpdParseError):
        parse("Error opening file")


def test_command_uses_crystaldiskmark_flags(tmp_path: Path) -> None:
    profile = diskspd.PROFILES[0]
    args = diskspd.command(tmp_path / "d.exe", tmp_path / "f.dat", profile, "write", 5, 2)
    assert {"-Sh", "-L", "-Rxml", "-w100", "-o8", "-t1", "-b1048576", "-d5", "-W2"} <= set(args)
    assert any(a.startswith("-Z") for a in args)
    read = diskspd.command(
        tmp_path / "d.exe", tmp_path / "f.dat", diskspd.PROFILES[3], "read", 5, 2
    )
    assert "-r" in read and "-w0" in read and not any(a.startswith("-Z") for a in read)


def test_find_cliff_detects_lasting_drop() -> None:
    speeds = [2000.0] * 10 + [1500.0] + [2000.0] * 3 + [400.0] * 20
    assert sustained.find_cliff(speeds, 4, 4, 0.6) == 14


def test_find_cliff_ignores_single_slow_chunk() -> None:
    speeds = [2000.0] * 10 + [300.0] + [2000.0] * 10
    assert sustained.find_cliff(speeds, 4, 4, 0.6) is None


def test_analyze_and_finding_for_slow_post_cache() -> None:
    chunk = 256 * 1024 * 1024
    chunks = [{"bytes": chunk, "seconds": chunk / 2e9} for _ in range(8)]
    chunks += [{"bytes": chunk, "seconds": chunk / 80e6} for _ in range(8)]
    curve = sustained.analyze(chunks)
    assert curve.cliff_index == 8
    assert curve.gb_before_cliff == pytest.approx(8 * chunk / 1e9)
    keys = {m.key for m in sustained.metrics_for("", curve, 500.0)}
    assert {"first_chunk", "average", "post_cache", "cache_gb"} <= keys
    found = sustained.findings_for("C:", curve, 500.0, 4.3)
    assert found and found[0].severity is Severity.WARNING


def test_no_cliff_means_no_post_cache_metric(tmp_path: Path) -> None:
    chunk = 256 * 1024 * 1024
    chunks = [{"bytes": chunk, "seconds": chunk / 1.5e9} for _ in range(12)]
    curve = sustained.analyze(chunks)
    assert curve.cliff_index is None
    assert {m.key for m in sustained.metrics_for("", curve, 1500.0)} == {"first_chunk", "average"}
    assert sustained.findings_for("C:", curve, 1500.0, 3.2) == []
    sustained.write_csv(tmp_path / "c.csv", curve, chunks)
    assert len((tmp_path / "c.csv").read_text(encoding="utf-8").splitlines()) == 13


def test_small_files_plan_is_deterministic() -> None:
    a, b = small_files.plan(200), small_files.plan(200)
    assert a == b
    assert all(4096 <= s <= 65536 and s % 4096 == 0 for s in a.sizes)
    assert len({p.parent for p in a.paths}) > 1


def test_small_files_pass(tmp_path: Path) -> None:
    files = small_files.plan(50)
    rates = small_files.one_pass(tmp_path / "run", files, b"x" * 65536)
    assert set(rates) == {"create", "stat", "read", "delete"}
    assert all(r > 0 for r in rates.values())
    assert not (tmp_path / "run" / "d0").exists()


def test_small_files_benchmark_cleans_up(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    ctx = make_context(tmp_path, Level.QUICK, Options(drives=(str(tmp_path),)))
    roomy = targets.Space(total=10**12, free=9 * 10**11)  # whatever the disk of this PC has
    monkeypatch.setattr(targets, "space", lambda _target: roomy)
    files = small_files.plan(30)
    monkeypatch.setattr(small_files, "plan", lambda _count: files)
    metrics, info = small_files.measure(ctx, targets.resolve(ctx)[0])
    assert len(metrics) == 4 and info["files"] == 30
    assert all(m.summary.n == 3 for m in metrics)
    assert not any(p.name.startswith("bench-suite-tmp") for p in tmp_path.iterdir())


def test_sequential_pass_portable(tmp_path: Path) -> None:
    result = sequential.one_pass(tmp_path / "s.bin", 8 * 1024 * 1024, 1024 * 1024)
    assert result.write_mb_s > 0 and result.read_mb_s > 0
    if sys.platform == "win32":
        assert result.read_mode == "none"
    assert not (tmp_path / "s.bin").exists()


def test_folder_target_gets_prefix_and_missing_skips(tmp_path: Path) -> None:
    ctx = make_context(tmp_path, options=Options(drives=(str(tmp_path),)))
    target = targets.resolve(ctx)[0]
    assert target.prefix.endswith("_") and target.base == tmp_path
    missing = make_context(tmp_path, options=Options(drives=(str(tmp_path / "nope"),)))
    with pytest.raises(BenchSkipped):
        targets.resolve(missing)


def test_require_space_skips_when_too_big(tmp_path: Path) -> None:
    ctx = make_context(tmp_path, options=Options(drives=(str(tmp_path),)))
    target = targets.resolve(ctx)[0]
    with pytest.raises(BenchSkipped):
        targets.require_space(target, 10**18)


@pytest.mark.parametrize(
    ("system", "kind", "warned"),
    [("windows", "NTFS", True), ("linux", "fuse.other", True), ("linux", "ext4", False)],
)
def test_a_drive_that_may_be_a_cloud_is_measured_and_said(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, system: str, kind: str, warned: bool
) -> None:
    monkeypatch.setattr(targets, "backing", lambda _p: volumes.Backing.UNKNOWN)
    monkeypatch.setattr(targets, "file_system", lambda _p: kind)
    said: list[object] = []
    ctx = make_context(tmp_path)
    ctx = dataclasses.replace(
        ctx,
        platform=dataclasses.replace(ctx.platform, os=system),
        progress=lambda text: said.append(getattr(text, "key", text)),
    )
    targets.require_disk(ctx, targets.resolve(ctx)[0])
    assert said == (["storage.target.progress.unknown_backing"] if warned else [])


def test_a_cloud_drive_is_refused_before_anything_is_written(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(targets, "backing", lambda _f: volumes.Backing.NO_DISK)
    monkeypatch.setattr(targets, "volume_name", lambda _p: "Google Drive")
    ctx = make_context(tmp_path, options=Options(drives=(str(tmp_path),)))
    before = sorted(tmp_path.rglob("*"))
    with pytest.raises(BenchSkipped, match="no physical disk"):
        targets.run_each(ctx, lambda _t: pytest.fail("measured"))
    assert sorted(tmp_path.rglob("*")) == before


def test_a_folder_in_memory_is_refused(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(targets, "file_system", lambda _f: "tmpfs")
    with pytest.raises(BenchSkipped):
        targets.run_each(make_context(tmp_path), lambda t: t)


def test_default_target_has_no_prefix(tmp_path: Path) -> None:
    target = targets.resolve(make_context(tmp_path))[0]
    assert target.prefix == ""


def test_scratch_is_removed_on_error(tmp_path: Path) -> None:
    ctx = make_context(tmp_path, options=Options(drives=(str(tmp_path),)))
    target = targets.resolve(ctx)[0]
    with pytest.raises(RuntimeError), targets.scratch(ctx, target, "t") as folder:
        (folder / "f").write_bytes(b"1")
        raise RuntimeError("boom")
    assert not folder.exists()


def test_slow_create_finding() -> None:
    slow = [Metric.of("create", "Create", "files/s", Better.HIGHER, [60.0, 70.0])]
    assert [f.id for f in small_files.findings_for("C:", slow)] == [
        "storage.small_files_slow_create"
    ]
    fast = [Metric.of("create", "Create", "files/s", Better.HIGHER, [3000.0])]
    assert small_files.findings_for("C:", fast) == []
