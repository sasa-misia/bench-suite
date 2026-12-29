"""Runner, run records, reports and comparison on a synthetic registry (no hardware)."""

import time
from pathlib import Path

import pytest

from benchsuite import cli
from benchsuite.core import i18n, results
from benchsuite.core.context import Context, Options
from benchsuite.core.model import (
    Benchmark,
    BenchSkipped,
    Better,
    Level,
    Metric,
    Outcome,
    Status,
    UsageError,
)
from benchsuite.core.paths import BenchPaths
from benchsuite.core.platform import current
from benchsuite.core.registry import DomainInfo, Registry
from benchsuite.core.runner import Runner, plan
from benchsuite.report import compare as compare_mod
from benchsuite.report import peers, render
from benchsuite.report.render import info_tables
from benchsuite.report.score import deltas, score

pytestmark = pytest.mark.usefixtures("demo_catalog")


def _ok(scale: float) -> Benchmark:
    def run(ctx: Context) -> Outcome:
        samples = ctx.repeat(lambda: 100.0 * scale, runs=3, warmup=0)
        return Outcome(metrics=[Metric.of("speed", "Speed", "MB/s", Better.HIGHER, samples)])

    return Benchmark("demo.ok", "demo", Level.QUICK, run)


def _skip(_ctx: Context) -> Outcome:
    raise BenchSkipped("no device")


def _boom(_ctx: Context) -> Outcome:
    raise RuntimeError("broken")


def _registry(scale: float) -> Registry:
    benches = (
        _ok(scale),
        Benchmark("demo.skip", "demo", Level.QUICK, _skip),
        Benchmark("demo.fail", "demo", Level.QUICK, _boom),
        Benchmark("demo.deep", "demo", Level.DEEP, _boom),
        Benchmark(
            "demo.other_os",
            "demo",
            Level.QUICK,
            _boom,
            platforms=frozenset({"plan9"}),
        ),
        Benchmark("demo.optin", "demo", Level.QUICK, _boom, opt_in="audio_loopback"),
    )
    return Registry((DomainInfo("demo", 0),), benches, {})


def _run(tmp_path: Path, scale: float, label: str) -> results.RunRecord:
    reg = _registry(scale)
    info = current()
    options = Options()
    the_plan = plan(reg, Level.QUICK, info, options)
    ids = [b.id for b in the_plan.runnable]
    assert ids == ["demo.ok", "demo.skip", "demo.fail"]  # deep, other OS and opt-in excluded
    runner = Runner(
        reg,
        BenchPaths(tmp_path / ".bench"),
        info,
        options,
        Level.QUICK,
        label,
        lambda _m: None,
        lambda _q: False,
    )
    return runner.run(the_plan)


def test_run_records_every_status_and_reloads(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr("benchsuite.core.conditions.wait_quiet", lambda _s: (1.0, 0.0))
    record = _run(tmp_path, 1.0, "a")
    status = {r.bench_id: r.status for r in record.results}
    assert status == {
        "demo.other_os": Status.UNSUPPORTED,
        "demo.ok": Status.OK,
        "demo.skip": Status.SKIPPED,
        "demo.fail": Status.FAILED,
    }
    failed = record.result("demo.fail")
    assert failed is not None and "broken" in str(failed.reason)
    done = record.result("demo.ok")
    assert done is not None and done.conditions["scheduling"][0]["program"] == "bench-suite"
    loaded = results.load(record.path)
    assert loaded.meta.complete
    assert loaded.results == record.results
    assert (tmp_path / ".bench" / "results" / "index.jsonl").is_file()


def test_reports_and_comparison(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("benchsuite.core.conditions.wait_quiet", lambda _s: (1.0, 0.0))
    a = _run(tmp_path, 1.0, "a")
    b = _run(tmp_path / "b", 1.5, "b")
    reg = _registry(1.0)
    i18n.set_language("it")
    try:
        html_path, md_path = render.write(a, reg)
        assert "Speed" in html_path.read_text(encoding="utf-8")
        assert "FALLITO" in md_path.read_text(encoding="utf-8")  # rendered in Italian
    finally:
        i18n.set_language("en")
    items, skipped = deltas(a, b, reg)
    assert not skipped
    assert len(items) == 1 and items[0].ratio == pytest.approx(1.5)
    assert score(items, reg) == (pytest.approx(150), {"demo": pytest.approx(150)})
    out = compare_mod.write([a, b], reg, BenchPaths(tmp_path / ".bench"))
    assert "<b>150</b>" in out[0].read_text(encoding="utf-8")


def test_resolve_latest_and_previous(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("benchsuite.core.conditions.wait_quiet", lambda _s: (1.0, 0.0))
    paths = BenchPaths(tmp_path / ".bench")
    first = _run(tmp_path, 1.0, "first")
    time.sleep(0.05)  # same minute: told apart by when run.json was written
    second = _run(tmp_path, 1.0, "second")
    assert results.resolve(paths, "latest") == second.path
    assert results.resolve(paths, "previous") == first.path
    with pytest.raises(UsageError):
        results.resolve(paths, "latest~5")


def test_unknown_selection_is_an_error() -> None:
    with pytest.raises(UsageError):
        _registry(1.0).select(Level.QUICK, domains=("nope",))


def test_info_tables_render_lists_of_records() -> None:
    info = {"top": [{"zz_a": "x", "zz_b": 1.234}, {"zz_a": "y", "extra": None}], "n": 3}
    [(name, headers, rows, total)] = info_tables(info)
    assert name == "top" and total == 2
    assert headers == ["zz_a", "zz_b", "extra"]  # no catalog label: the field name
    assert rows[0] == ["x", "1.23", "—"] and rows[1] == ["y", "—", "—"]


def test_a_test_in_standby_is_marked_and_not_compared(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr("benchsuite.core.conditions.wait_quiet", lambda _s: (1.0, 0.0))
    monkeypatch.setattr("benchsuite.core.awake.standby_since", lambda _m: 0.0)
    awake_run = _run(tmp_path, 1.0, "a")
    monkeypatch.setattr("benchsuite.core.awake.standby_since", lambda _m: 42.04)
    asleep = _run(tmp_path / "b", 1.5, "b")
    result = asleep.result("demo.ok")
    assert result is not None and result.conditions["standby_s"] == 42.0
    other = asleep.result("demo.other_os")
    assert other is not None and "standby_s" not in other.conditions  # never started
    for pair in ((awake_run, asleep), (asleep, awake_run)):
        items, skipped = deltas(*pair, _registry(1.0))
        assert not items and [s.bench_id for s in skipped] == ["demo.ok"]
    assert "standby for 42 s" in render.to_markdown(asleep, _registry(1.0))
    page = render.to_html(asleep, _registry(1.0))
    assert page.count("--level quick --only demo.ok") == 1  # what to repeat, above the problems
    assert "in standby" not in render.to_markdown(awake_run, _registry(1.0))
    monkeypatch.setattr("benchsuite.core.awake.standby_since", lambda _m: None)
    unknown = _run(tmp_path / "c", 1.0, "c")
    assert "not known whether" in render.to_markdown(unknown, _registry(1.0))
    paths = BenchPaths(tmp_path / ".bench")
    monkeypatch.setattr("benchsuite.report.peers.measures_performance", lambda *_a: True)
    cli.first_reference(asleep, paths, _registry(1.0))
    cli.first_reference(unknown, BenchPaths(tmp_path / "c" / ".bench"), _registry(1.0))
    assert peers.saved(BenchPaths(tmp_path / "c" / ".bench"), "quick") is None
    assert peers.saved(paths, "quick") is None
    cli.first_reference(awake_run, paths, _registry(1.0))
    assert peers.saved(paths, "quick")
