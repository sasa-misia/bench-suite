# AGENTS.md

Instructions for AI agents (and humans) working on this repository — the single source; other
agent files only point here. Rules, not a manual: details are one link away. When a rule is in
the way of the user's request, ask.

## What this project is

bench-suite: a modular, portable PC benchmark suite. It measures how a machine performs in real
use (real-time audio, gaming/GPU, rendering and video, data processing, programming, local AI,
storage, memory, CPU, network) with repeatable, statistically summarised numbers, and finds
problems the user can fix. Runs on any PC: the launcher downloads everything into `.bench/`.

**Diagnosing the PC you run on, not developing?** Follow [the field guide](docs/field-guide.md)
instead of this file.

Read first: [README.md](README.md), [docs/README.md](docs/README.md),
[adding a benchmark](docs/adding-a-benchmark.md).

## Commands

```powershell
.\bench.ps1 run --level quick            # Windows; ./bench.sh on Linux/macOS (same arguments)
.\bench.ps1 run --level standard --domains audio,cpu --label studio
.\bench.ps1 help [topic]                 # quick guide; a command, module or benchmark
.\bench.ps1 clean                        # remove what an interrupted run left
.\bench.ps1 list                         # domains, benchmarks, downloads
.\bench.ps1 compare previous latest      # A/B comparison of two runs
.\bench.ps1 check                        # format + lint + types + tests + conventions + agents
.\bench.ps1 check --fix                  # format and auto-fix first
.bench\venv\Scripts\python scripts/build_app.py [--check]   # desktop app: the exe, or only its tests
```

`.\bench.ps1 check` must pass before any commit: gate the commit on its exit status, never on
piped output. `agents <cmd>` means `.bench\venv\Scripts\python scripts/agents.py <cmd>`
(`.bench/venv/bin/python` on Linux/macOS).

## Pillars (never weakened; changed only by the maintainer)

1. **Never invent; state assumptions.** Missing data stays missing (never a silent default);
   missing or invalid is an issue, never "ok". Derived values only from an authoritative source,
   and labelled. Every assumption is stated — in the code where the rule lives, where the value
   is consumed, in the pull request and in replies. Read what inputs say, not what producers
   usually write. Errors are never swallowed: they reach the caller with their context.
2. **One consistent, clean, intuitive interface** on every surface (CLI flags and output,
   `run.json` format, metric ids and units, findings, reports): one concept, one name, one
   representation everywhere, from shared registries and reusable building blocks. Units come
   from `core/units.py`; results follow [results format](docs/results-format.md); reports are
   built from `report/blocks.py`.
3. **Reuse and extend the shared code; no redundancy, no dead branches.** Look up the
   [code map](docs/codemap.md) and `agents codemap` before writing a helper; extend or update the
   existing one, never a near-copy. Code left unused by a change is removed in the same change.
   One concept, one definition: one domain model and logic, one name, one representation, one
   [glossary](docs/glossary.md) entry, added in the same pull request. Tunable values live in
   `src/benchsuite/parameters/<domain>.py`, per level, each citing its source; `scripts/conventions.py`
   (run by the check) guards it, `python scripts/conventions.py --write` tightens the baseline.
4. **Modern standard practice; elegant, efficient code.** Python ≥ 3.11, mypy strict, ruff.
   Tests first for behaviour changes; the simplest design that fits; small focused files
   (≈ 200–400 lines, 800 max); immutable updates (frozen dataclasses); no needless work;
   comments say _why_; conventional commits.
5. **Robust, secure, fast, clean, scalable.** Validate at boundaries; never execute untrusted
   input; no secrets in code or logs; measure hot paths before and after on realistic inputs;
   layers with one direction of dependency (`domains` → `core`, `report` → `core`; `core` never
   imports a domain). Numerical: explicit units, tolerances central, never `==` on floats,
   seeds fixed, results checked against reference values. Readers of tool outputs (7-Zip,
   DiskSpd, llama-bench, ffmpeg…) are tested on recorded real output of each pinned version.

## Product rules (do not break)

1. Every timed measurement is repeated and reported with median, 95% CI and stability flag;
   a single sample is labelled as such (`core/stats.py`, `Context.repeat`).
2. A value that was not measured is absent, never 0; the result says why (`Status` + reason).
3. Downloads are pinned by version and SHA-256, HTTPS only, and land in `.bench/`; above
   `AUTO_DOWNLOAD_MAX_MB` they are listed with their size and need a yes (`core/fetch.py`).
4. Nothing outside `.bench/` is installed or changed, and **nothing is left behind**: temporary
   files live in one folder named `*temp-safe-to-delete*` (on the internal disk when `.bench` is on
   an external one), removed and reported also after errors (`core/footprint.py`). Benchmarks
   never modify system settings; findings *recommend* fixes, the user applies them.
5. Results stay local and untracked (`.bench/results/<host>-<machine id>/<date>_<time>_<level>_<what>[_<label>]/`).
6. Every finding carries evidence, a recommendation and the source of its threshold.
7. Every run shows its progress in the terminal and writes a complete log
   (`logs/run.log`: steps, conditions, commands, downloads, tracebacks) for debugging.

## Engineering conventions

- The repository is in English only: code, ids, comments, every document (README included),
  commits, pull requests and releases. **No user-facing sentence in code**: user
  text is `T("key", **params)` with catalogs in `src/benchsuite/locales/<lang>/` (English and
  Italian today; the UI follows `--lang`, `bench config lang`, else the system language).
  `tests/test_i18n.py` guards the files ([i18n](docs/i18n.md)).
- Every source file starts with one sentence saying what it is for (feeds the code map).
- A benchmark id is `<domain>.<name>`; metric keys are stable `snake_case` — renaming one breaks
  comparisons with older runs (treat it as a format change: [results format](docs/results-format.md)).
- Portable path first; Windows-only depth (C#/PowerShell in `native/windows/`) as extra metrics
  or a separate benchmark with `platforms`.
- Docs, plans and changelogs change in the same pull request as the behaviour they describe
  ([process](docs/agents/process.md)).

## How work flows

- Finished work goes to a pull request on GitHub; the maintainer reviews and merges. Never push
  to `main`. Steps: the `ship-change` skill.
- Checks run **locally**; Actions minutes are limited, so CI starts only on request: add the `ci`
  label to a pull request with big or platform-sensitive changes
  ([process](docs/agents/process.md)).
- Fix the class, not the instance: a reported bug that reveals a class of problems is fixed,
  and tested, for the whole class; the pull request names the class.
- Other repositories and outward actions (issues, comments, messages, deploys elsewhere,
  repository settings) are off-limits without explicit consent; problems found in dependencies
  go to [known issues](docs/known-issues.md).
- Parallel sessions: one task = one worktree + one branch + one pull request; the board
  `.agents/board/` of the main checkout says who owns what — read it before starting
  ([parallel work](docs/agents/parallel-work.md)). Sibling branches are checked against each
  other for conflicts before they are reported ready.
- At the end of each task, the `retrospective` skill (usually: nothing to change). Workflow
  changes go through `evolve-workflow`: [lessons](docs/agents/lessons.md),
  [workflow changelog](docs/agents/workflow-changelog.md).

## Domain peculiarities

- Benchmarks measure the machine *as it is*: power plan, antivirus, background load change the
  numbers. The runner waits for a quiet CPU and records conditions; compare like with like.
- Running two benchmarks at once (e.g. parallel agent sessions) corrupts both: real runs are
  one at a time per machine; tests marked `hardware` are excluded from the check.
- Windows probes compile with the .NET Framework `csc.exe` present on every Windows; Bitdefender
  and other AVs may block unsigned exes — see [known issues](docs/known-issues.md).

## Where to find what

| Need                                                  | Where                                                    |
| ----------------------------------------------------- | -------------------------------------------------------- |
| Find a doc                                            | [docs/README.md](docs/README.md)                         |
| Reuse code, hot-spot files                            | [docs/codemap.md](docs/codemap.md), `agents codemap`     |
| What a word means; add a concept                      | [docs/glossary.md](docs/glossary.md)                     |
| Why something was decided                             | [docs/decisions/](docs/decisions/README.md)              |
| What is done, next, open                              | [docs/roadmap.md](docs/roadmap.md)                       |
| Add or change a benchmark                             | [docs/adding-a-benchmark.md](docs/adding-a-benchmark.md) |
| Add or change user-facing text, add a language        | [docs/i18n.md](docs/i18n.md)                             |
| Review a change against pillars and product rules     | `change-reviewer` agent                                  |
| Check measurement method and statistics               | `measurement-reviewer` agent                             |
| Hunt swallowed errors and invented defaults           | `silent-failure-hunter` agent                            |
| Ship a change (pull request, cleanup)                 | `ship-change` skill                                      |
| Look back at the end of a task                        | `retrospective` skill                                    |
| Record a lesson, add an agent or skill, change a rule | `evolve-workflow` skill                                  |

Agents and skills live in `.agents/` (neutral source); harness folders are generated from it
by `agents sync` — edit the source, never the generated copy.
