# bench-suite

Modular, repeatable benchmarks that show **what a PC is really worth in real use** — real-time
audio and music production, gaming and GPU, rendering and video, data processing, programming,
local AI, plus CPU, memory, storage and network — and **what is wrong with it and how to fix it**.

- **Runs on any PC**: the launcher downloads everything it needs (uv, Python, libraries, tools,
  models) into the local, untracked `.bench/` folder. Nothing is installed in the system and no
  administrator rights are needed: the few tests that do need them ask with the Windows prompt,
  only for their own step, after saying in the terminal what they are about to do.
- **Objective, reliable numbers**: every measurement is repeated; the report shows the median and
  its confidence interval, and flags unstable measurements. Before each test the runner waits for
  the machine to be idle and records the conditions (background load, battery, RAM).
- **Real workloads**: industry-standard tools with pinned versions and checksums (7-Zip, DiskSpd,
  ffmpeg, Blender Open Data, llama.cpp, PresentMon, DuckDB TPC-H…), so results can also be compared
  with public databases.
- **Diagnosis**: every problem found comes with its evidence, the source of the threshold and a
  step-by-step guide, including how to undo the fix and how to check it.
  The program never changes system settings.
- **Speaks your language**: the app, the terminal and the reports are in English and Italian, and
  follow the system language ([how to choose](#commands)).

## Quick start

Steps, advice and running from a USB stick: **[QUICKSTART.md](QUICKSTART.md)**. In the terminal: `help`.

**With the app (Windows)**: download `bench-suite.exe` from the
[releases](https://github.com/sasa-misia/bench-suite/releases), put it in an empty folder and open it
(it is not signed: if Windows warns you, choose "More info", then "Run anyway"). Pick the level,
modules and tests, follow the progress, then open and compare the results. The exe contains the
suite and unpacks it into a `bench-suite` folder beside itself; Python and the tools are downloaded
when needed. To build it from source: `.bench\venv\Scripts\python scripts/build_app.py` (the exe goes
to `dist\`).

**From the terminal**, Windows (PowerShell):

```powershell
.\bench.ps1 run --level quick --open
```

Linux / macOS:

```sh
./bench.sh run --level quick --open
```

On a new Windows PC, PowerShell may block scripts: `bench.cmd` takes the same commands
(`bench.cmd run --level quick --open`) and always works. Double-clicking it runs the standard level
and opens the report.

### Commands

| Command | What it does |
| --- | --- |
| `run --level quick` | health check of this PC in 10–15 minutes, without large downloads; the numbers are too unstable to compare different PCs |
| `run --level standard` | the reference comparison between PCs: the level to use on every PC (the plan shown at the start estimates how long it takes) |
| `run --level deep` | the same measurements for longer, plus large downloads (Blender, an 8B LLM): hours. Only for a specific problem, with `--domains` or `--only` (see the [quick guide](QUICKSTART.md#which-level)) |
| `run --domains audio,cpu` | only some modules; `--only id1,id2` for single benchmarks; `--exclude` |
| `run --label "after-bios"` | a label in the name of the results folder |
| `run --drive D` | the drive to run the storage tests on |
| `run --gpu NAME` | the GPU to test (part of its name), or `all`; without it, the main one |
| `run --audio-loopback` | real latency of the audio interface (cable from an output to an input) |
| `run --game-process game.exe` | frame times of a running game (PresentMon) |
| `help`, `help audio`, `help cpu.7zip` | quick guide; help on a command, a module or a test (also `--help`: `audio --help`) |
| `clean` | deletes the temporary files left by an interrupted run (never the results) |
| `list` | modules, benchmarks, downloads needed |
| `devices` | GPUs, drives and audio outputs, with what to write in the options |
| `runs` | saved runs |
| `pc` | says whether the PC is ready for a run right now: free memory, CPU load, power supply |
| `compare previous latest --open` | A/B comparison (more than two runs are fine; the first is the reference) |
| `report latest` | builds the report again |
| `fetch --level deep --yes` | downloads everything in advance, to use a PC offline later (`--offline`) |
| `scan --open` | a picture of the state of the PC: hardware, background apps, startup, disk space, events, installed programs |
| `config reference latest` | the run that counts as 100 in the scores (without one, the next full run of each level becomes it) |
| `--lang en` / `--lang it` | language of the terminal and the reports for one command (works with every command) |
| `config lang en` / `config lang auto` | saves the language (`auto`, the default, follows the system) |

## Where the results go

```
.bench/results/<pc-name>-<id>/<date>_<time>_<level>_<what>[_<label>]/
  report.html   report.md   run.json   logs/run.log   raw/<benchmark>/
```

`<what>` says what was run: `full`, the modules (`audio`, `audio-cpu`), one test (`cpu.7zip`) or how
many (`3-modules`, `2-tests`), in the language in use. Example:
`2026-12-22_10-30_quick_full_studio`. Folders created before version 0.3.0 keep their names.

During a run the terminal shows every step, the time elapsed and an estimate of the time left;
`logs/run.log` records everything (measured conditions, commands, downloads, errors in detail) to
find out where and why something went wrong. The report of a past run can be built again in another
language: `report latest --lang it`.

Full format: [docs/results-format.md](docs/results-format.md). Modules and benchmarks:
[docs/domains.md](docs/domains.md).

## How to read the results

- **Median** = the typical value; **±%** = the confidence interval of the median (with its actual
  confidence, which depends on the number of repetitions); **unstable** = the variability is above
  5%: repeat with the PC idle and plugged in. Series of observations (ping, seconds of continuous
  load) show the p5–p95 range instead of a confidence interval.
- In a **comparison** a difference counts only if it exceeds the measurement noise (10%) and the
  confidence intervals do not overlap. Only measurements with the same workload (same level and
  parameters) are compared, and not when only one of the PCs was on battery or other programs were
  using the CPU. For smaller differences, repeat the tests with the PC idle.
- The **score** is relative to a reference run: 100 = the same, 120 = 20% better (geometric mean per
  test, module and overall). It is not an absolute scale: to compare two PCs, use the same reference.
- To see several PCs in one report, copy their folders into `.bench/results/`.
- Results hold for the state the PC is in (power plan, antivirus, drivers): the report lists it, so
  that like is compared with like.

## Licence

Free to use, change and share: [MIT licence](LICENSE). `bench-suite.exe` also contains components by
other authors: their licences are in `THIRD_PARTY_LICENSES.txt` and
`RUST_STANDARD_LIBRARY_LICENSES.html`, beside the exe and in the `bench-suite` folder it creates. The
tools downloaded for the tests (ffmpeg, Blender, AI models…) keep their own licences.

## For developers

```powershell
.\bench.ps1 check        # formatting, lint, types, tests, conventions
```

Instructions for agents and developers: [AGENTS.md](AGENTS.md); documentation:
[docs/](docs/README.md); adding a benchmark: [docs/adding-a-benchmark.md](docs/adding-a-benchmark.md).
