# Adding a benchmark

A benchmark answers one question about real use ("how many DSP chains does this PC sustain at
128 samples without dropouts?", "how fast does it run a 1B LLM?") with **objective, repeatable
numbers**, and explains problems it finds with **findings** that say what to do.

## Where things go

| What | Where |
| --- | --- |
| Domain package (one per area of use) | `src/benchsuite/domains/<domain>/__init__.py` exposing `DOMAIN`, `BENCHMARKS`, `TOOLS` |
| One benchmark's logic | `src/benchsuite/domains/<domain>/<name>.py`, a `run(ctx) -> Outcome` function |
| Tunable values (sizes, durations, repetitions, thresholds) | `src/benchsuite/parameters/<domain>.py`, per level, each with its source |
| External tools and models | `ToolSpec` in the domain's `TOOLS` (pinned version, URL, SHA-256, size) |
| Native Windows probes | `native/windows/<Name>.cs` (built by `core.native.build`) or `<name>.ps1` (`core.proc.powershell_json`) |
| Tests | `tests/domains/test_<domain>.py` (pure logic, parsers on recorded samples); hardware smoke tests marked `@pytest.mark.hardware` |

The registry discovers domain packages automatically; nothing else needs editing.

## The contract

```python
def run(ctx: Context) -> Outcome:
    size = ctx.param(ZLIB_INPUT_MB)                  # per-level value from parameters/<domain>.py
    samples = ctx.repeat(lambda: one_pass(size), runs=ctx.param(RUNS), warmup=1)
    return Outcome(
        metrics=[Metric.of("zlib_1t", T("cpu.zlib.metric.one_thread"), "MB/s", Better.HIGHER, samples)],
        info={"input_mb": size},                     # facts that explain the numbers
        findings=[...],                              # objective problems, with a recommendation
    )
```

- **Repeat** every timed measurement (`ctx.repeat`, ≥ 3 runs at standard) so the report shows the
  median, the 95% CI and an instability flag. One-shot long runs (Blender, TPC-H) may use 1 run
  at quick and more at deep. Time with `time.perf_counter()`.
- **Repeats vs series**: `Metric.of(...)` samples are independent repeats (median + CI of the
  median). Observations inside one measurement — pings, per-second throughput, frame-time
  windows, chunks of one long write — use `Metric.of(..., series=True)`: no CI is claimed and
  comparisons use only the noise floor. Prefer one sample per repeat (e.g. the median of each
  run's series) when the benchmark repeats.
- **Same key, same workload**: a metric key must mean the same workload on every machine and
  OS at a given level. Record every workload parameter (sizes, threads, dictionary, scale
  factor, resolution) in `info` under `workload` (a flat dict); `bench compare` refuses to
  compare metrics whose workload differs. A different workload is a different key.
- **Headline first**: list the metrics a user compares first; the report shows the first two on
  the test's closed row (`TEST_ROW_METRICS`), the rest when it is opened. In `info`, short facts
  become a grid, texts longer than `INFO_NOTE_CHARS` (assumptions, conventions) a list, and
  lists of flat records tables, all under the test's details.
- **Never invent**: a value that could not be measured is absent (no metric), never 0. Raise
  `BenchUnsupported("why")` when this platform/hardware cannot run it, `BenchSkipped("why")` when a
  precondition is missing (no audio device, not enough free space). Any other exception marks the
  benchmark FAILED with the message — do not catch and hide it.
- **Real workloads first**: prefer the industry tool (7-Zip, DiskSpd, llama-bench, Blender
  benchmark, ffmpeg, DuckDB TPC-H) or a kernel doing what the real application does. A synthetic
  kernel must say in `what` which real use it stands for.
- **Portable first**: implement the portable path (Python/numpy/psutil or a tool with assets for
  every OS); add Windows-only depth (C#, PowerShell, ETW counters) as extra metrics or a separate
  benchmark with `platforms=frozenset({"windows"})`.
- **Units** come from `core/units.py`; add a unit there before using it. Metric keys are stable
  ids (`snake_case`): renaming one breaks comparisons with older runs.
- **Findings** (`Finding`) carry `severity`, `message`, `evidence` (the measured numbers),
  `recommendation` (what to do) and `source` (why the threshold is what it is).
- **GPU tests** set `per_gpu=True`, test `ctx.gpu` (find it in a tool's list with
  `ctx.gpu.find(names)`), record its name in `info["gpu_tested"]`, and skip their CPU part when
  `ctx.gpu_only`.
- **Tables in the report**: an `info` entry that is a list of flat dicts (sorted by relevance,
  values rounded) is shown as a collapsible table; scalars as a short details line.
- **Evidence**: save tool outputs under `ctx.raw_dir` (pass `log_to=` to `core.proc.run`).
  Scratch files go in `ctx.work_dir` (deleted afterwards). The runner creates both folders.
  Never write anywhere else; a test that must write on another drive uses
  `core/footprint.py: outside_folder`, which names, records and removes the folder.
- **Parameters**: no numeric literal in logic except 0, 1, 2, indexes and percent `* 100`
  (`scripts/conventions.py` counts them). Values per level are dicts
  `{"quick": …, "standard": …, "deep": …}`.
- **Levels**: `min_level` QUICK = minutes total for the whole domain, no downloads > 50 MB;
  STANDARD = the comparison between PCs (~5 min per domain); DEEP = long sustained loads and
  large downloads.
- **Downloads**: only through `ToolSpec` + `ctx.tools.path(tool_id)`; HTTPS, pinned version, SHA-256
  from the publisher (GitHub release `digest`, `.sha256` files, Hugging Face LFS oid).

## Text and languages

All user-facing text goes through catalog keys: see [i18n](i18n.md). No sentence in code.

## Tests

- Parsers of tool output are tested on recorded real output (`tests/domains/samples/`).
- Pure computations (statistics, thresholds → findings) are tested with synthetic inputs.
- `tests/helpers.py: make_context(tmp_path, level)` builds a `Context` for running a benchmark in
  a test; hardware tests are marked `@pytest.mark.hardware` and use the quick level.
