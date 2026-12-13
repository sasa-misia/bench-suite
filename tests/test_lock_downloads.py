"""Run lock and per-level / self-managed downloads in the runner."""

import os
from pathlib import Path

import pytest

from benchsuite.core.context import Context, Options
from benchsuite.core.lock import RunLockedError, run_lock
from benchsuite.core.model import Benchmark, Level, Outcome, Status
from benchsuite.core.paths import BenchPaths
from benchsuite.core.platform import current
from benchsuite.core.registry import DomainInfo, Registry
from benchsuite.core.runner import Runner, plan

pytestmark = pytest.mark.usefixtures("demo_catalog")


def test_lock_blocks_a_live_owner_and_takes_over_a_stale_one(tmp_path: Path) -> None:
    lock = tmp_path / "run.lock"
    lock.write_text(str(os.getppid()), encoding="utf-8")  # a live process that is not us
    with pytest.raises(RunLockedError), run_lock(lock):
        pass
    lock.write_text("999999999", encoding="utf-8")  # no such process: stale
    with run_lock(lock):
        assert lock.read_text(encoding="utf-8") == str(os.getpid())
    assert not lock.exists()


def _seen(ctx: Context) -> Outcome:
    return Outcome(info={"approved": ctx.downloads_approved})


def _registry(mb: float) -> Registry:
    bench = Benchmark(
        "demo.own",
        "demo",
        Level.QUICK,
        _seen,
        level_tools={"deep": ("big-model",)},
        self_download_mb=lambda _p, _l: mb,
    )
    return Registry((DomainInfo("demo", 0),), (bench,), {})


def test_level_tools() -> None:
    bench = _registry(0).benchmarks[0]
    assert bench.tools_for(Level.QUICK) == ()
    assert bench.tools_for(Level.DEEP) == ("big-model",)


@pytest.mark.parametrize(
    ("mb", "answer", "status", "approved"),
    [
        (0.0, False, Status.OK, True),  # nothing left to download
        (900.0, False, Status.SKIPPED, None),  # declined: the benchmark does not run
        (900.0, True, Status.OK, True),  # accepted: the benchmark may download
    ],
)
def test_self_downloads_are_confirmed_by_the_runner(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    mb: float,
    answer: bool,
    status: Status,
    approved: bool | None,
) -> None:
    monkeypatch.setattr("benchsuite.core.conditions.wait_quiet", lambda _s: (1.0, 0.0))
    reg = _registry(mb)
    questions: list[str] = []

    def confirm(q: str) -> bool:
        questions.append(q)
        return answer

    runner = Runner(
        reg,
        BenchPaths(tmp_path / ".bench"),
        current(),
        Options(),
        Level.QUICK,
        "",
        lambda _m: None,
        confirm,
    )
    the_plan = plan(reg, Level.QUICK, current(), Options(), only=("demo.own",))
    record = runner.run(the_plan)
    result = record.result("demo.own")
    assert result is not None and result.status == status
    assert result.info.get("approved") == approved
    assert bool(questions) == (mb > 0)
    if questions:
        assert "900 MB" in str(questions[0])
