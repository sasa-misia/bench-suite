"""Layout of the reports as dashboards: every PC at a glance, details folded, nothing invented."""

from __future__ import annotations

import dataclasses
import re
from pathlib import Path

import pytest

from benchsuite.core import registry
from benchsuite.core.i18n import set_language
from benchsuite.core.model import BenchResult, Finding, Severity, Status
from benchsuite.core.paths import BenchPaths
from benchsuite.core.results import RunRecord
from benchsuite.parameters.report import REPORT_OTHER_PCS
from benchsuite.report import compare, matrix, pcs, peers, render
from tests.test_dashboard import _metric, _result, _run

SUMMARY = {
    "computer": "LENOVO 82QG",
    "cpu": "12th Gen Intel(R) Core(TM) i7-1260P",
    "gpus": ["Intel(R) Iris(R) Xe Graphics"],
    "ram_gb": 16.89,
    "ram_modules": 8,
    "ram_mts": [4800],
    "os": "Microsoft Windows 11 Home",
    "os_build": "10.0.26300",
}


@pytest.fixture
def paths(tmp_path: Path) -> BenchPaths:
    return BenchPaths(tmp_path / ".bench")


def _with(result: BenchResult, **conditions: object) -> BenchResult:
    return dataclasses.replace(result, conditions=conditions)


def _inventory(summary: dict[str, object], *findings: Finding) -> BenchResult:
    item = _result("system.inventory", findings=findings)
    return dataclasses.replace(item, info={"summary": summary})


def _pc(paths: BenchPaths, host: str, name: str, value: float, **conditions: object) -> RunRecord:
    cpu = _with(_result("cpu.compress", _metric("a", value)), quiet=True, **conditions)
    return _run(paths, host, name, cpu, _inventory({**SUMMARY, "cpu": f"{host} CPU"}))


def test_short_hardware_names_drop_trademarks_only() -> None:
    assert pcs.short_hw("12th Gen Intel(R) Core(TM) i7-1260P") == "12th Gen Intel Core i7-1260P"
    assert pcs.short_hw("AMD Ryzen 7 5800X 8-Core Processor") == "AMD Ryzen 7 5800X"
    assert pcs.short_hw("Intel(R) Arc(TM) A750 Graphics") == "Intel Arc A750 Graphics"
    assert pcs.short_hw("") == ""


def test_power_and_load_are_read_never_assumed(paths: BenchPaths) -> None:
    mains = pcs.summary(_pc(paths, "a", "a_0_quick", 1, on_battery=False))
    battery = pcs.summary(_pc(paths, "b", "b_0_quick", 1, on_battery=True))
    unknown = pcs.summary(_pc(paths, "c", "c_0_quick", 1))
    assert (mains.power, battery.power, unknown.power) == ("ac", "battery", None)
    assert (mains.busy, mains.measured) == (0, 1)
    assert mains.cpu == "a CPU" and mains.ram == "16.9 GB · 8 × 4 800 MT/s"
    bare = _run(paths, "d", "d_0_quick", _result("cpu.compress", _metric("a", 1)))
    assert pcs.summary(bare).cpu is None  # no inventory: nothing to show, not "unknown CPU"


def test_run_report_shows_every_pc_with_the_reference_first(paths: BenchPaths) -> None:
    reg = registry.load()
    ref = _pc(paths, "ref", "2026-01-01_0_quick", 1)
    other = _pc(paths, "other", "2026-01-02_0_quick", 3)
    run = _pc(paths, "this", "2026-01-03_0_quick", 2)
    page = render.to_html(run, reg, peers.Peers(ref, others=(other,)), "bench")
    matrix = page[page.index('class="card matrix"') :]
    assert matrix.index("ref") < matrix.index("this") < matrix.index("other")
    assert re.search(r'class="[^"]*\bthis\b', matrix)  # this PC is marked
    for score in ("100", "200", "300"):
        assert f">{score}<" in matrix


def test_long_texts_and_raw_tables_are_folded(paths: BenchPaths) -> None:
    long = "assumption: " + "x" * 200
    item = dataclasses.replace(
        _result("cpu.compress", _metric("a", 1)),
        info={"rule": long, "threads": 8, "top": [{"app": "a.exe", "cpu": 1.0}]},
    )
    page = render.to_html(_run(paths, "pc", "a_0_quick", item), registry.load())
    card = page[page.index('id="cpu"') :]
    folded = card[card.index("<details") : card.index("</details>")]
    assert long in folded and "a.exe" in folded
    assert card.index("<details") < card.index(long)


def test_unreadable_runs_are_counted_and_folded(paths: BenchPaths) -> None:
    run = _pc(paths, "pc", "a_0_quick", 1)
    bad = tuple(f"C:/x/run{i}/run.json: format 1.0" for i in range(11))
    page = render.to_html(run, registry.load(), peers.Peers(run, unreadable=bad), "bench")
    summary = re.search(r"<summary[^>]*>([^<]*11[^<]*)</summary>", page)
    assert summary is not None and "run0" not in summary.group(1)
    assert page.index("<details", page.index("run0") - 2000) < page.index("run0")


def test_problem_cards_fold_evidence_and_guide(paths: BenchPaths) -> None:
    misses = Finding(
        "audio.deadline_misses", Severity.WARNING, "audio", "misses", evidence="EVIDENCE"
    )
    run = _run(paths, "pc", "a_0_quick", _inventory(SUMMARY, misses))
    page = render.to_html(run, registry.load(), cmd="bench")
    card = page[page.index('class="card problem') :]
    assert card.index("misses") < card.index("<details") < card.index("EVIDENCE")


@pytest.mark.parametrize("lang", ["en", "it"])
def test_comparison_shows_who_each_pc_is(paths: BenchPaths, lang: str) -> None:
    reg = registry.load()
    hot = Finding("system.disk_temp", Severity.CRITICAL, "system", "hot")
    ref = _pc(paths, "ref", "2026-01-01_0_quick", 1, on_battery=False)
    laptop = _run(
        paths,
        "laptop",
        "2026-01-02_0_quick",
        _with(_result("cpu.compress", _metric("a", 2)), quiet=False, on_battery=True),
        _result("data.fft", _metric("f", 1)),
        _inventory({**SUMMARY, "cpu": "laptop CPU"}, hot),
    )
    set_language(lang)
    try:
        page = compare.to_html([ref, laptop], reg)
        text = compare.to_markdown([ref, laptop], reg)
    finally:
        set_language("en")
    cards = page[: page.index('class="card matrix"')]
    for word in ("ref CPU", "laptop CPU", "Iris Xe Graphics", "16.9 GB"):
        assert word in cards and word in text
    labels = {"en": ("battery", "mains", "busy"), "it": ("batteria", "rete elettrica", "occupato")}
    for word in labels[lang]:
        assert word in cards.lower()
    assert "data.fft" in page and "data.fft" in text  # measured on one PC only: said, with why
    assert "<script" not in page and not re.search(r"(src|href)=.?http|@import|url\(", page)
    assert "@media print" in page and "prefers-color-scheme: dark" in page


def test_comparison_lists_the_worst_problems_of_each_pc(paths: BenchPaths) -> None:
    hot = Finding("system.disk_temp", Severity.CRITICAL, "system", "hot")
    note = Finding("system.vbs_on", Severity.INFO, "system", "vbs")
    ref = _pc(paths, "ref", "2026-01-01_0_quick", 1)
    sick = _run(paths, "sick", "2026-01-02_0_quick", _inventory(SUMMARY, hot, note))
    page = compare.to_html([ref, sick], registry.load())
    cards = page[: page.index('class="card matrix"')]
    title = "Performance that drops with heat"
    assert cards.count(title) == 1 and "vbs" not in cards


def test_skipped_tests_and_partial_conditions_are_not_counted_as_done(paths: BenchPaths) -> None:
    skipped = dataclasses.replace(_result("gpu.raster"), status=Status.SKIPPED, reason="no")
    quiet = _with(_result("cpu.compress", _metric("a", 1)), quiet=True, on_battery=False)
    run = _run(paths, "pc", "a_0_quick", quiet, skipped, _inventory(SUMMARY))
    s = pcs.summary(run)
    assert (s.ok, s.tests, s.measured, s.powered) == (2, 3, 1, 1)
    chips = "".join(pcs.condition_chips(s))
    assert "mains in 1/3 tests" in chips and "idle in 1/3 tests" in chips
    assert "2/3 tests completed" in render.to_html(run, registry.load())


def test_a_missing_score_says_why(paths: BenchPaths) -> None:
    reg = registry.load()
    small = dataclasses.replace(_result("data.fft", _metric("f", 1)), info={"workload": {"n": 1}})
    big = dataclasses.replace(small, info={"workload": {"n": 2}})
    ref = _run(paths, "ref", "a_0_quick", _result("cpu.compress", _metric("a", 1)), small)
    run = _run(paths, "pc", "b_0_quick", _result("cpu.compress", _metric("a", 2)), big)
    page = render.to_html(run, reg, peers.Peers(ref), "bench")
    matrix = page[page.index('class="card matrix"') :]
    assert "measured, but not compared" in matrix  # data was measured on both PCs
    row = page[page.index('id="b-data.fft"') :]
    assert "different workload" in row[: row.index("</summary>")]


def test_scores_have_one_tone_rule() -> None:
    assert matrix.tone(109.9)[0] == "same" and matrix.tone(90.1)[0] == "same"
    assert matrix.tone(110)[0] == "up" and matrix.tone(90)[0] == "down"


def test_other_pcs_past_the_limit_are_counted(paths: BenchPaths) -> None:
    reg = registry.load()
    ref = _pc(paths, "ref", "2026-01-01_0_quick", 1)
    for i in range(REPORT_OTHER_PCS + 2):
        _pc(paths, f"pc{i}", f"2026-01-02_{i}_quick", 2)
    run = _pc(paths, "this", "2026-01-03_0_quick", 2)
    peers.save(paths, "quick", ref)
    found = peers.find(run, paths, reg)
    assert len(found.others) == REPORT_OTHER_PCS and found.left_out == 2
    assert "2 other PCs not shown" in render.to_html(run, reg, found)
    assert "2 other PCs not shown" in render.to_markdown(run, reg, found)


def test_untrusted_names_are_escaped(paths: BenchPaths) -> None:
    evil = '<img src=x onerror=alert(1)>"'
    item = dataclasses.replace(
        _result("cpu.compress", _metric("a", 1)), info={"note": evil, "rows": [{"n": evil}]}
    )
    saved = _run(paths, "pc", "a_0_quick", item, _inventory({**SUMMARY, "cpu": evil}))
    run = dataclasses.replace(saved, meta=dataclasses.replace(saved.meta, host=evil, label=evil))
    ref = _pc(paths, "ref", "b_0_quick", 1)
    reg = registry.load()
    for page in (render.to_html(run, reg, peers.Peers(ref)), compare.to_html([ref, run], reg)):
        assert "<img" not in page and "onerror=alert(1)>" not in page


def test_bad_hardware_values_stay_absent(paths: BenchPaths) -> None:
    odd = {"cpu": 7, "gpus": "Radeon", "ram_gb": "lots", "ram_mts": ["fast"], "os": None}
    s = pcs.summary(_run(paths, "pc", "a_0_quick", _inventory(odd)))
    assert (s.cpu, s.gpu, s.ram, s.os) == (None, None, None, None)
