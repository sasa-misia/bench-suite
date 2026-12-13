"""Scores against a reference, the dashboard page and the resolution guides."""

from __future__ import annotations

import ast
from pathlib import Path

import pytest

from benchsuite import cli
from benchsuite.core import registry, results
from benchsuite.core.i18n import SUPPORTED, catalog, set_language
from benchsuite.core.model import BenchResult, Better, Finding, Metric, Severity, Status
from benchsuite.core.paths import BenchPaths
from benchsuite.core.results import RunMeta, RunRecord
from benchsuite.report import guides, peers, render
from benchsuite.report.score import goodness, scores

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


def _run(paths: BenchPaths, host: str, name: str, *items: BenchResult) -> RunRecord:
    folder = paths.results / host / name
    folder.mkdir(parents=True)
    meta = RunMeta(
        schema="2.0", tool_version="0", run_id=name, label="", level=name.split("_")[2],
        host=host, started_at="2026-01-01T10:00:00+01:00", finished_at="", platform={},
        options={}, selection=(), complete=True,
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
    assert [o.meta.host for o in peers.find(old, paths, reg).others] == ["one"]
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
    assert "<script" not in page and "http" not in page.split("</style>")[0]  # self-contained
    fix = catalog(lang)
    # The critical problem comes first, and names the other finding as a possible cause.
    audio, paging = fix["fix.audio_dropouts.title"], fix["fix.pagefile.title"]
    assert page.index(audio) < page.index(paging)
    assert fix["dashboard.causes"] in page
    assert "run --only audio.dsp_rt,audio.device_stream" in page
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
    without = {i for i in ids if not guides.guide_for(i) and not guides.matches(i, NO_GUIDE)}
    assert not without, f"findings without a guide (report/guides.py): {sorted(without)}"
    both = {i for i in ids if guides.guide_for(i) and guides.matches(i, NO_GUIDE)}
    assert not both


def test_guides_answer_real_findings_and_name_real_benchmarks() -> None:
    # `system.two_*` and the like are built from tuples: their checks are listed here.
    ids = _finding_ids() | {"system.two_wifi", "system.two_bluetooth", "system.tuning_harmful"}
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
