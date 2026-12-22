"""Tests of the cpu domain: 7-Zip parser on recorded output, corpus, analysis of curves."""

from __future__ import annotations

import zlib
from pathlib import Path

import numpy as np
import pytest

from benchsuite.core.i18n import Text
from benchsuite.core.model import Level, Severity
from benchsuite.core.registry import load
from benchsuite.domains.cpu import blas, compress, compress_work, corpus, sustained_analysis
from benchsuite.domains.cpu.sevenzip import MODE_MULTI, command, metrics_for
from benchsuite.domains.cpu.sevenzip_parse import SevenZipParseError, parse
from tests.helpers import make_context

SAMPLES = Path(__file__).parent / "samples"


def _sample(name: str) -> str:
    return (SAMPLES / name).read_text(encoding="utf-8")


def test_parse_single_thread_three_passes() -> None:
    out = parse(_sample("7zr_26.06_i7-1260p_mmt1_3pass.txt"))
    assert (out.version, out.arch, out.threads) == ("26.06", "x86", 1)
    assert [p.compress.rating_mips for p in out.passes] == [2070, 2908, 2658]
    assert [p.decompress.rating_mips for p in out.passes] == [2419, 2593, 1754]
    assert out.passes[0].dict_log2 == 22
    assert out.avg_compress.rating_mips == 2546
    assert out.tot_rating_mips == 2401
    assert out.freq_1t_mhz[0] > 0


def test_parse_multi_thread_three_passes() -> None:
    out = parse(_sample("7zr_26.06_i7-1260p_mt_3pass.txt"))
    assert out.threads == 16
    assert out.ram_usage_mb == 521
    assert len(out.passes) == 3
    assert out.passes[0].compress == out.passes[0].compress.__class__(21548, 1072, 1956, 20962)
    assert (out.tot_usage_pct, out.tot_ru_mips, out.tot_rating_mips) == (1012, 1624, 16361)
    # 7-Zip's total is the mean of the compression and decompression ratings
    avg = (out.avg_compress.rating_mips + out.avg_decompress.rating_mips) / 2
    assert abs(avg - out.tot_rating_mips) <= 1


def test_parse_default_dictionary_ladder() -> None:
    out = parse(_sample("7zr_26.06_i7-1260p_default.txt"))
    assert [p.dict_log2 for p in out.passes] == [22, 23, 24, 25]
    assert out.tot_rating_mips == 19327


def test_parse_rejects_garbage() -> None:
    with pytest.raises(SevenZipParseError):
        parse("7-Zip (r) 26.06 (x86)\nnothing else")


def test_metrics_one_sample_per_pass() -> None:
    out = parse(_sample("7zr_26.06_i7-1260p_mt_3pass.txt"))
    metrics = {m.key: m for m in metrics_for(out, "nt", MODE_MULTI)}
    assert metrics["compress_nt"].samples == (20962.0, 17696.0, 17046.0)
    title = metrics["compress_nt"].title
    assert isinstance(title, Text)
    assert (title.key, title.params["mode"]) == ("cpu.7zip.metric.compress", MODE_MULTI)
    note = metrics["compress_nt"].note
    assert isinstance(note, Text)
    assert note.params == {"threads": 16, "dict_log2": 22}
    assert metrics["total_nt"].samples[0] == (20962 + 13602) / 2


def test_a_ladder_of_dictionaries_is_not_mixed_as_noise() -> None:
    out = parse(_sample("7zr_26.06_i7-1260p_default.txt"))
    largest = max(p.dict_log2 for p in out.passes)
    metrics = {m.key: m for m in metrics_for(out, "nt", MODE_MULTI)}
    assert len(metrics["compress_nt"].samples) < len(out.passes)
    assert metrics["compress_nt"].note.params["dict_log2"] == largest  # type: ignore[union-attr]


def test_command_pins_threads_and_dictionary() -> None:
    assert command(Path("7zr.exe"), 3, 22, 1)[1:] == ["b", "3", "-mmt1", "-md22"]


def test_corpus_is_deterministic_and_mixed() -> None:
    size = 200_000
    first = corpus.build(size, 1)
    assert len(first) == size
    assert first == corpus.build(size, 1)
    assert first != corpus.build(size, 2)
    ratio = len(first) / len(zlib.compress(first, 6))
    assert 1.3 < ratio < 6  # neither trivial nor incompressible
    with pytest.raises(ValueError):
        corpus.build(0, 1)


def test_compress_work_round_trip() -> None:
    settings = compress_work.Settings(100_000, 50_000, 6, 1, 2, 3)
    data = compress_work.prepare(settings)
    assert zlib.decompress(data.zlib_packed) == data.zlib_plain
    assert compress_work.work("zlib_decompress") == 2 * 100_000
    assert compress_work.work("lzma_compress") == 50_000
    with pytest.raises(ValueError):
        compress_work.work("bogus")


def test_scaling_metrics() -> None:
    single = dict.fromkeys(compress_work.OPS, 10.0)
    multi = dict.fromkeys(compress_work.OPS, 80.0)
    m = {x.key: x.value for x in compress.scaling_metrics(single, multi, 16, 12)}
    assert m["speedup_nt"] == pytest.approx(8.0)
    assert m["efficiency_logical"] == pytest.approx(50.0)
    assert m["efficiency_physical"] == pytest.approx(8 / 12 * 100)


def test_gflops_sample_counts_flops() -> None:
    a = np.eye(64)
    assert blas.matmul_flops(64) == 2 * 64**3
    assert blas.gflops_sample(a, a, 0.01) > 0


def test_sustained_analysis_detects_throttling() -> None:
    curve = [50.0, 100.0] + [100.0] * 5 + [90.0] * 3 + [60.0] * 10
    a = sustained_analysis.analyze(curve, 1.0, 2.0, 5.0)
    assert a.initial == (100.0,) * 5
    assert a.sustained == (60.0,) * 9
    assert a.drop_pct == pytest.approx(40.0)
    assert a.minimum == 60.0  # the settle samples are excluded
    findings = sustained_analysis.findings_for(a, 30.0, 8.0, on_battery=True)
    assert [f.id for f in findings] == ["cpu.sustained_throttling"]
    assert findings[0].severity is Severity.WARNING
    assert findings[0].area == "cpu"
    message, evidence = findings[0].message, findings[0].evidence
    assert isinstance(message, Text) and isinstance(evidence, Text)
    assert message.key == "cpu.sustained.finding.throttling.message"
    assert message.params["drop"] == pytest.approx(40.0)
    assert evidence.key == "cpu.sustained.finding.evidence_on_battery"
    assert evidence.params["sustained"] == 60.0


def test_sustained_per_second_values_are_a_series() -> None:
    a = sustained_analysis.analyze([100.0] * 20, 1.0, 2.0, 5.0)
    metrics = {m.key: m for m in sustained_analysis.metrics_for(a, "GFLOPS")}
    assert metrics["initial"].summary.series and metrics["sustained"].summary.series
    assert metrics["sustained"].summary.ci_low is None  # no CI claimed for a series
    assert not metrics["drop"].summary.series


def test_sustained_analysis_oscillation_and_ok() -> None:
    steady = [100.0] * 20
    assert (
        sustained_analysis.findings_for(
            sustained_analysis.analyze(steady, 1.0, 2.0, 5.0), 30.0, 8.0, None
        )
        == []
    )
    wobbly = [100.0] * 10 + [100.0, 70.0] * 5
    found = sustained_analysis.findings_for(
        sustained_analysis.analyze(wobbly, 1.0, 2.0, 5.0), 30.0, 8.0, None
    )
    assert "cpu.sustained_oscillation" in [f.id for f in found]


def test_sustained_analysis_rejects_short_curve() -> None:
    with pytest.raises(ValueError):
        sustained_analysis.analyze([1.0] * 5, 1.0, 2.0, 5.0)


def test_domain_registered() -> None:
    reg = load()
    ids = [b.id for b in reg.benchmarks if b.domain == "cpu"]
    assert ids == ["cpu.compress", "cpu.7zip", "cpu.blas", "cpu.sustained"]
    assert reg.domain("cpu").order == 10
    assert "7zip" in reg.tools


@pytest.mark.hardware
def test_blas_runs_here(tmp_path: Path) -> None:
    out = blas.run(make_context(tmp_path, Level.QUICK))
    keys = {m.key for m in out.metrics}
    assert {"fp64_1t", "fp64_nt", "fp32_1t", "fp32_nt"} <= keys
