# 0002 — Architecture: portable Python core, pinned tools, levels, statistics

- Status: Proposed
- Date: 2026-12-13
- Decided by: the maintainer (choices confirmed in the setup session)

## Context

The first version (now removed) was Windows-only PowerShell + C# with a Python report. It
silenced errors (`SilentlyContinue`, missing values counted as 0), measured each test once,
relied on synthetic micro-kernels (prime sieve, naive matmul) and deprecated WinSAT, carried
thresholds tuned to one machine, and kept 240 MB of binaries and results in the folder.

## Decision

- **Portable core in Python** (≥ 3.11), run through **uv**: `bench.ps1` / `bench.sh` download a
  pinned, checksummed uv into `.bench/`, which installs a managed Python and the locked venv
  there. Nothing is installed system-wide; no admin needed.
- **Domains as plugins**: `src/benchsuite/domains/<domain>/` exposes `DOMAIN`, `BENCHMARKS`,
  `TOOLS`; discovered automatically. Windows-only depth lives in `native/windows/` (C# compiled
  on demand by the always-present .NET Framework `csc.exe`, PowerShell for CIM/counters).
- **Real workloads first**: industry tools pinned by version and SHA-256 (7-Zip, DiskSpd,
  ffmpeg, Blender Open Data launcher, llama.cpp `llama-bench`, PresentMon, zig cc) and real
  engines (DuckDB TPC-H, polars, scikit-learn, wgpu), downloaded on demand into `.bench/tools`.
- **Three levels**: quick (health check, minutes), standard (the comparison between PCs),
  deep (sustained loads, large downloads). Downloads above 200 MB need confirmation.
- **Statistics**: repeated samples; median as headline, 95% CI of the median, CV with an
  instability flag; comparisons use a noise floor and non-overlapping CIs; domain indexes are
  geometric means of per-metric ratios (SPEC-style), never invented weights or 0–1000 scores.
- **Conditions recorded**: before each benchmark the runner waits for a quiet CPU and records
  background load, power source, available RAM.
- **Findings** are objective checks with evidence, recommendation and source; the tool never
  changes system settings.

## Consequences

Any PC with internet (or a pre-filled `.bench/` via `bench fetch`) can run the suite. Numbers
are comparable across machines and over time; public databases (Blender Open Data, llama.cpp,
7-Zip) give external context. Linux/macOS coverage grows benchmark by benchmark; Windows-only
ones say so.

## Alternatives considered

- Keep PowerShell + C#: no portability, weak data analysis; rejected.
- Commercial suites (3DMark, PCMark, Geekbench): licences, not scriptable/portable, opaque
  scores; rejected (PresentMon covers real games instead of a synthetic game test).
- A single 0–1000 score: hides what is good or bad; replaced by per-domain indexes vs a chosen
  reference run.
