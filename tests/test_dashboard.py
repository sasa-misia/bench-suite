"""Scores against a reference, the dashboard page and the resolution guides."""

from __future__ import annotations

import ast
import dataclasses
import json
import re
from pathlib import Path

import pytest

from benchsuite import cli
from benchsuite.core import registry, results
from benchsuite.core.i18n import SUPPORTED, catalog, set_language
from benchsuite.core.model import BenchResult, Better, Finding, Metric, Severity, Status
from benchsuite.core.paths import BenchPaths
from benchsuite.core.results import RunMeta, RunRecord
from benchsuite.report import compare, guides, peers, render
from benchsuite.report.score import deltas, goodness, scores

SRC = Path(__file__).resolve().parents[1] / "src" / "benchsuite"

# Findings that state a condition of the run or a fact, with nothing to repair.
NO_GUIDE = (
    "*.partial", "*_partial", "system.power_plan", "system.antivirus_realtime",
    "audio.dsp_load_off_target", "pcstate.apps_not_evaluated", "pcstate.prefetch_denied",
    "pcstate.unclassified_processes", "integrity.path_entries", "integrity.dotnet",
    "integrity.sip_off",
)  # fmt: skip


def _metric(key: str, value: float, better: Better = Better.HIGHER) -> Metric:
    return Metric.of(key, key, "MB/s", better, [value] * 3)


def _result(bench: str, *metrics: Metric, findings: tuple[Finding, ...] = ()) -> BenchResult:
    domain = bench.split(".", maxsplit=1)[0]
    return BenchResult(
        bench, domain, Status.OK, "", metrics, {}, findings, "2026-01-01T10:00:00+01:00", 1.0, {}
    )


def _run(
    paths: BenchPaths, host: str, name: str, *items: BenchResult,
    os: str = "windows", complete: bool = True,
) -> RunRecord:  # fmt: skip
    folder = paths.results / host / name
    folder.mkdir(parents=True)
    meta = RunMeta(
        schema="2.0", tool_version="0", run_id=name, label="", level=name.split("_")[2],
        host=host, started_at="2026-01-01T10:00:00+01:00", finished_at="", platform={"os": os},
        options={}, selection=(), complete=complete,
    )  # fmt: skip
    record = RunRecord(meta, items, folder)
    results.save(record)
    return record


@pytest.fixture
def paths(tmp_path: Path) -> BenchPaths:
    return BenchPaths(tmp_path / ".bench")


def test_goodness_follows_the_direction_and_refuses_zeros() -> None:
    assert goodness(_metric("a", 10), _metric("a", 20)) == pytest.approx(2)
    lower = [_metric("a", v, Better.LOWER) for v in (10, 20, 0)]
    assert goodness(lower[0], lower[1]) == pytest.approx(0.5)
    assert goodness(lower[0], lower[2]) is None  # zero misses: no ratio, never "infinitely good"
    info = _metric("a", 10, Better.INFO)
    assert goodness(info, info) is None


def test_verdicts_without_a_ratio(paths: BenchPaths) -> None:
    """Changes to or from zero, and neutral values, are not called measurement noise."""

    def run(name: str, *values: float) -> RunRecord:
        directions = (Better.LOWER, Better.LOWER, Better.LOWER, Better.INFO, Better.HIGHER)
        metrics = [
            _metric(f"m{i}", v, b) for i, (v, b) in enumerate(zip(values, directions, strict=True))
        ]
        return _run(paths, "pc", name, _result("audio.dsp_rt", *metrics))

    a, b = run("a_0_quick", 10, 0, 0, 10, 0), run("b_0_quick", 0, 10, 0, 40, 5)
    items, _ = deltas(a, b, registry.load())
    assert [d.verdict for d in items] == ["better", "worse", "same", "changed", "better"]
    text = compare.to_markdown([a, b], registry.load())
    assert "worse (was 0)" in text and "nan" not in text


def test_a_benchmark_with_many_metrics_counts_as_one(paths: BenchPaths) -> None:
    def run(name: str, one: float, many: float, state: float, net: float) -> RunRecord:
        return _run(
            paths, "pc", name,
            _result("cpu.compress", _metric("a", one)),
            _result("cpu.blas", *(_metric(f"m{i}", many) for i in range(9))),
            _result("pcstate.processes", _metric("count", state, Better.LOWER)),
            _result("network.latency", _metric("rtt", net)),
        )  # fmt: skip

    got = scores(run("a_0_quick", 1, 1, 1, 1), run("b_0_quick", 4, 1, 50, 9), registry.load())
    assert got.domains["cpu"] == pytest.approx(200)  # sqrt(4 × 1), not dragged by nine metrics
    assert got.domains["network"] == pytest.approx(900)
    assert "pcstate" not in got.domains  # the state of the PC is not a performance
    assert got.overall == pytest.approx(200)  # the connection is not the PC
    assert got.metrics == 11


def test_different_levels_are_not_scored(paths: BenchPaths) -> None:
    item = _result("cpu.compress", _metric("a", 1))
    a, b = _run(paths, "pc", "a_0_quick", item), _run(paths, "pc", "b_0_deep", item)
    got = scores(a, b, registry.load())
    assert got.overall is None and len(got.not_comparable) == 1


def test_audio_devices_are_compared_only_alike_and_never_scored(paths: BenchPaths) -> None:
    item = _result("audio.device_stream", _metric("jitter", 1, Better.LOWER))
    hdmi = dataclasses.replace(item, info={"device": "LU28R55 (AMD High Definition Audio)"})
    speakers = dataclasses.replace(item, info={"device": "Speakers (Realtek(R) Audio)"})
    a, b = _run(paths, "a", "a_0_quick", hdmi), _run(paths, "b", "b_0_quick", speakers)
    assert not deltas(a, b, registry.load())[0]
    c = _run(paths, "c", "c_0_quick", hdmi)
    assert deltas(a, c, registry.load())[0]  # the same device: compared, shown
    assert scores(a, c, registry.load()).domains == {}  # but the PC score is audio.dsp_rt only
    engine = _result("audio.dsp_rt", _metric("misses", 1, Better.LOWER))
    d, e = _run(paths, "d", "d_0_quick", engine, hdmi), _run(paths, "e", "e_0_quick", engine)
    assert set(scores(d, e, registry.load()).domains) == {"audio"}


def test_the_page_says_what_the_score_leaves_out(paths: BenchPaths) -> None:
    reg = registry.load()

    def page(ref: RunRecord, run: RunRecord) -> str:
        html = render.to_html(run, reg, peers.Peers(ref), "bench")
        assert ("Overall score" in html) and "None" not in html
        return html + render.to_markdown(run, reg, peers.Peers(ref), "bench")

    one = _result("cpu.compress", _metric("a", 1))
    other = dataclasses.replace(_result("cpu.blas", _metric("b", 1)), info={"workload": {"n": 1}})
    bigger = dataclasses.replace(other, info={"workload": {"n": 2}})
    net = _result("network.latency", _metric("rtt", 5))
    ref = _run(paths, "a", "a_0_quick", one, other, net)
    got = page(ref, _run(paths, "b", "b_0_quick", one, bigger))
    assert got.count("1 tests left out of the score: cpu.blas") == 2
    got = page(ref, _run(paths, "c", "c_0_quick", bigger))
    assert "cpu.blas" in got and "No test in common" not in got
    got = page(ref, _run(paths, "d", "d_0_quick", net))
    assert got.count("not part of the overall score: see them below") == 2
    got = page(ref, _run(paths, "e", "e_0_quick", _result("data.fft", _metric("f", 1))))
    assert got.count("No test in common") == 2
    gone = render.to_html(ref, reg, peers.Peers(None, "x/y"))
    assert gone.count("is gone or unreadable") == 2 and "No reference for this level" not in gone


def test_unreadable_and_partial_runs_of_other_pcs(paths: BenchPaths) -> None:
    reg = registry.load()
    cpu, data = _result("cpu.compress", _metric("a", 1)), _result("data.fft", _metric("b", 1))
    ref = _run(paths, "one", "2026-01-01_0_quick", cpu, data)
    full = _run(paths, "two", "2026-01-02_0_quick", cpu, data)
    _run(paths, "two", "2026-01-03_0_quick", cpu)  # later, with only one test
    stopped = _run(paths, "three", "2026-01-04_0_quick", cpu, data, complete=False)
    slept = dataclasses.replace(cpu, conditions={"standby_s": 30.0})
    _run(
        paths,
        "two",
        "2026-01-03_1_quick",
        slept,
        dataclasses.replace(data, conditions=slept.conditions),
    )
    newer = _run(paths, "four", "2026-01-05_0_quick", cpu)
    file = newer.path / results.RUN_FILE
    data_json = json.loads(file.read_text(encoding="utf-8"))
    data_json["meta"]["new_field"] = 1  # written by a later version
    file.write_text(json.dumps(data_json), encoding="utf-8")
    peers.save(paths, "quick", ref)
    found = peers.find(ref, paths, reg)
    assert [o.path for o in found.others] == [full.path] and not stopped.meta.complete
    assert len(found.unreadable) == 1 and "new_field" in found.unreadable[0]
    assert "new_field" in render.to_html(ref, reg, found)


def test_guides_follow_the_system_and_repeat_the_test_that_found_it(paths: BenchPaths) -> None:
    misses = Finding("audio.deadline_misses", Severity.WARNING, "audio", "m", recommendation="DO")
    disk = Finding("system.disk_temp", Severity.WARNING, "system", "hot")
    item = _result("system.inventory", findings=(misses, disk))
    (first, second) = guides.applied(_run(paths, "w", "a_0_quick", item))
    assert {first.guide.id, second.guide.id} == {"audio_dropouts", "overheating"}
    assert first.verify[0] == second.verify[0] == "system.inventory"
    linux = _run(paths, "l", "a_0_quick", item, os="linux")
    assert [g.guide.id for g in guides.applied(linux)] == ["overheating"]
    page = render.to_html(linux, registry.load())
    assert "powercfg" not in page and "DO" in page


def test_a_finding_with_a_guide_keeps_its_own_advice_once(paths: BenchPaths) -> None:
    found = [
        Finding(f"render.hw_below_realtime_{n}", Severity.INFO, "render", n, recommendation="DO")
        for n in ("a", "b")
    ]
    run = _run(paths, "w", "a_0_quick", _result("render.video_encode", findings=tuple(found)))
    assert render.to_html(run, registry.load()).count("<li>DO</li>") == 1


def test_every_run_is_a_row_of_one_score_grid(paths: BenchPaths) -> None:
    item = _result("cpu.compress", _metric("a", 1))
    runs = [_run(paths, "pc", f"{i}_0_quick", item) for i in range(7)]
    page = compare.to_html(runs, registry.load())
    assert page.count('class="card matrix"') == 1 and page.count('<th scope="row">') == 7


def test_reference_and_other_pcs(paths: BenchPaths) -> None:
    reg = registry.load()
    item = _result("cpu.compress", _metric("a", 1))
    ref = _run(paths, "one", "2026-01-01_0_quick", item)
    old = _run(paths, "two", "2026-01-02_0_quick", item)
    new = _run(paths, "two", "2026-01-03_0_quick_label", item)
    _run(paths, "three", "2026-01-04_0_standard", item)  # another level
    _run(paths, "four", "2026-01-05_0_quick", _result("system.inventory"))  # nothing measured
    assert peers.find(ref, paths, reg) == peers.Peers(None)
    peers.save(paths, "quick", ref)
    found = peers.find(ref, paths, reg)
    assert found.reference == ref
    assert [o.meta.run_id for o in found.others] == [new.meta.run_id]
    # The reference's PC is the reference row of the reports, never also an "other" PC.
    assert peers.find(old, paths, reg).others == ()
    (ref.path / results.RUN_FILE).unlink()
    gone = peers.find(new, paths, reg)
    assert gone.reference is None and "2026-01-01" in gone.missing  # said, not ignored


def test_reference_from_the_command_line(
    paths: BenchPaths, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setattr(BenchPaths, "default", classmethod(lambda _cls: paths))
    _run(paths, "pc", "2026-01-01_0_quick", _result("cpu.compress", _metric("a", 1)))
    assert cli.main(["config", "reference", "latest", "--lang", "en"]) == 0
    assert peers.saved(paths, "quick") == "pc/2026-01-01_0_quick"
    assert cli.main(["config", "reference", "--lang", "en"]) == 0
    assert "2026-01-01_0_quick" in capsys.readouterr().out
    assert cli.main(["config", "reference", "none", "--lang", "en"]) == 0
    assert peers.saved(paths, "quick") is None
    _run(paths, "pc", "2026-01-02_0_quick", _result("system.inventory"))
    assert cli.main(["config", "reference", "latest", "--lang", "en"]) == 2
    assert cli.main(["config", "lang", "fr", "--lang", "en"]) == 2


@pytest.mark.parametrize("lang", SUPPORTED)
def test_dashboard_page(paths: BenchPaths, lang: str) -> None:
    reg = registry.load()
    evil = Finding("system.no_pagefile", Severity.WARNING, "system", "<script>alert(1)</script>")
    misses = Finding("audio.deadline_misses", Severity.CRITICAL, "audio", "misses")
    run = _run(
        paths, "pc", "2026-01-01_0_quick",
        _result("cpu.compress", _metric("a", 2)),
        _result("system.inventory", findings=(evil, misses)),
    )  # fmt: skip
    ref = _run(paths, "ref", "2026-01-01_1_quick", _result("cpu.compress", _metric("a", 1)))
    set_language(lang)
    try:
        page = render.to_html(run, reg, peers.Peers(ref), "bench")
        text = render.to_markdown(run, reg, peers.Peers(ref), "bench")
        bare = render.to_html(run, reg)
    finally:
        set_language("en")
    assert '<div class="big">200</div>' in page
    assert "<script" not in page and not re.search(r"(src|href)=.?http|@import|url\(", page)
    fix = catalog(lang)
    # The critical problem comes first, and names the other finding as a possible cause.
    audio, paging = fix["fix.audio_dropouts.title"], fix["fix.pagefile.title"]
    assert page.index(audio) < page.index(paging)
    assert fix["dashboard.causes"] in page
    assert "run --level quick --only system.inventory,audio.dsp_rt,audio.device_stream" in page
    assert "200" in text and audio in text
    assert '<div class="big mut">—</div>' in bare  # no reference: no invented score


# --- guides ----------------------------------------------------------------------------------


def _finding_ids() -> set[str]:
    """Every finding id the code can produce; the variable part of an id becomes "x"."""
    helpers = {
        "domains/system": ("finding", "system."),
        "domains/integrity": ("finding", "integrity."),
        "domains/pcstate": ("_f", "pcstate."),
    }
    ids: set[str] = set()
    for path in SRC.rglob("*.py"):
        folder = path.parent.relative_to(SRC).as_posix()
        name, prefix = helpers.get(folder, ("", ""))
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
            if not (isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.args):
                continue
            first = node.args[0]
            if node.func.id == "Finding":
                prefix_here = ""
            elif name and node.func.id == name:
                prefix_here = prefix
            else:
                continue
            for option in (first.body, first.orelse) if isinstance(first, ast.IfExp) else (first,):
                if isinstance(option, ast.Constant):
                    ids.add(prefix_here + str(option.value))
                elif isinstance(option, ast.JoinedStr):
                    parts = [
                        str(v.value) if isinstance(v, ast.Constant) else "x" for v in option.values
                    ]
                    ids.add("".join(parts))
    return ids - {"system.x", "integrity.x", "pcstate.x"}  # the helpers themselves


def test_every_problem_has_a_guide() -> None:
    ids = _finding_ids()
    assert len(ids) > 60 and "pcstate.bsod" in ids and "system.two_wifi" not in NO_GUIDE
    guided = {i for i in ids for os in ("windows", "linux") if guides.guide_for(i, os)}
    without = {i for i in ids - guided if not guides.matches(i, NO_GUIDE)}
    assert not without, f"findings without a guide (report/guides.py): {sorted(without)}"
    assert not {i for i in guided if guides.matches(i, NO_GUIDE)}


def test_guides_answer_real_findings_and_name_real_benchmarks() -> None:
    # `system.two_*` and the like are built from tuples: their checks are listed here.
    # audio.mmcss_unavailable: stored by runs before 0.2.5, still answered.
    ids = _finding_ids() | {"system.two_wifi", "system.two_bluetooth", "system.tuning_harmful"}
    ids |= {"audio.mmcss_unavailable"}
    benches = {b.id for b in registry.load().benchmarks}
    for guide in guides.GUIDES:
        assert set(guide.verify) <= benches, guide.id
        for pattern in (*guide.answers, *guide.causes):
            assert any(guides.matches(i, (pattern,)) for i in ids), f"{guide.id}: {pattern}"


def test_guides_have_the_same_steps_in_every_language() -> None:
    for guide in guides.GUIDES:
        texts = [catalog(lang)[f"fix.{guide.id}.steps"] for lang in SUPPORTED]
        assert len({len(t.splitlines()) for t in texts}) == 1, guide.id
        # The commands are the same, whatever the language around them.
        commands = [[c for c in t.split("`")[1::2] if "PA" not in c] for t in texts]
        assert all(c == commands[0] for c in commands), guide.id
    used = {g.id for g in guides.GUIDES}
    assert used == {k.split(".")[1] for k in catalog("en") if k.startswith("fix.")}
