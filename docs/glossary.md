# Glossary

One definition for every concept users meet, for users and developers alike. Each entry says
what the word means, where it appears (with its representation in a registry — an icon, an
error code, a config key, a unit — when it has one) and where to read more. A word means one thing everywhere: a change that brings a new
concept adds its entry here in the same pull request, and the concept's code has one domain
definition and one logic ([AGENTS.md](../AGENTS.md), pillar 3). "To be defined" marks a concept
whose definition is not settled yet.

Entry format, alphabetical under a letter heading:

```
### Term

What it means, in one to three plain sentences; how it differs from a neighbouring term.

Where: the screens, endpoints, commands, fields or files that show it. Registry key (if any).
Defined in: `path/to/domain/module` · See: link to the doc that explains it.
```

## A

### Anomaly signal

A fact about a running program that has an innocent explanation but is also typical of unwanted
software, with a weight (strong, medium, weak). Only strong signals, or two medium ones, become
a warning. Never called malware; command lines are matched but never stored or shown.

Where: `pcstate.anomalies`. Defined in: `src/benchsuite/domains/pcstate/anomalies_logic.py`,
weights in `parameters/anomalies.py`.

### App, engine

The app is the desktop window (`native/app`); the engine is the command line it starts and reads
(`bench … --events`, `--json`). All the rules are in the engine.

Where: `dist/bench-suite.exe`. Defined in: `native/app/src/engine.rs`, `src/benchsuite/cli_output.py`
· See: [app protocol](app-protocol.md).

## B

### Benchmark

One measured question about real use, with id `<domain>.<name>` (e.g. `audio.dsp_rt`). Produces
metrics, info and findings, or a status saying why it did not.

Where: `bench list`, reports, `run.json` `results[].bench_id`.
Defined in: `src/benchsuite/core/model.py` (`Benchmark`) · See: [adding a benchmark](adding-a-benchmark.md).

## C

### Conditions

The state of the machine measured right before a benchmark: background CPU load, whether the
runner had to wait for a quiet machine, power source, battery, available RAM. After it: the
seconds the PC spent in standby meanwhile.

Where: report ("Conditions"), `run.json` `results[].conditions`.
Defined in: `src/benchsuite/core/conditions.py`.

### Control measure

A fixed calculation (SHA-256, about half a second) timed before every benchmark, on one thread
and on all. Not a score: between two runs of the same PC a difference above 15% (median of 6 tests or more) says that the
PC was in another state, and the report warns. Never used between two PCs.

Where: warning in the report and in the comparison; `conditions.control_1t_ms`, `control_nt_ms`.
Defined in: `src/benchsuite/core/control.py`, `src/benchsuite/report/state.py`.

### Coverage

How many tests a score rests on, out of those it could use ("over 18 of 25 tests"). A comparison
of several runs scores them over the metrics they have in common.

Where: next to the score. Defined in: `src/benchsuite/report/score.py` (`Scores.tests`).

## D

### Domain

An area of real use grouping benchmarks (system, cpu, memory, storage, audio, gpu, render,
data, dev, ai, network). Each is a package discovered automatically.

Where: `--domains`, report sections. Defined in: `src/benchsuite/core/registry.py` (`DomainInfo`) ·
See: [domains](domains.md).

### Driver latency

How long one driver's deferred procedure call (DPC) or interrupt handler (ISR) runs at once, per
driver, from a kernel trace: another quantity than driver time (a share of the CPU). One run of
more than about 0.5 ms can make audio crackle at small buffers.

Where: `audio.driver_latency`. Defined in: `native/windows/etwdpc.c`,
`src/benchsuite/domains/audio/driver_latency.py`.

### Driver time

Share of a CPU spent in interrupt handlers and in the work they defer: Windows ISR and DPC time,
Linux irq and softirq time (another quantity: softirq also counts network and timer work, so it
has its own metric keys and no threshold). Long bursts of it delay audio callbacks.

Where: `audio.dsp_rt` metrics and findings. Defined in: `native/portable/audiort_sampler.h`,
`src/benchsuite/domains/audio/rt_report.py`.

## E

### Elevation

A test that needs administrator rights for one step (`Benchmark.asks_admin`) asks for them with
the Windows prompt (UAC) for that program only; the terminal first says which program and what
it does. No or no answer skips the test with the reason. Never clicked by an agent.

Where: plan at the start, progress lines. Defined in: `src/benchsuite/core/elevate.py`.

## F

### Finding

An objective observation that flags a problem or explains a result, with severity
(`info`, `warning`, `critical`), evidence, recommendation and the source of its threshold.

Where: report "Problems and observations", `run.json` `findings`. Defined in: `src/benchsuite/core/model.py`.

### Footprint

The folders a run touches: `.bench` and its temporary folder (`temp-safe-to-delete`), which moves
to the internal disk when `.bench` is on an external drive (USB, SD, network).

Where: terminal at start and end of a run, `run.json` `meta.preflight.storage`, `bench clean`.
Defined in: `src/benchsuite/core/footprint.py`, `core/drives.py`.

## G

### Guide

How to solve one kind of problem: why it happens, steps, how to go back, which benchmarks verify
the fix. One guide answers several findings; other findings of the run appear as possible causes.

Where: report "What to fix". Defined in: `src/benchsuite/report/guides.py`, texts in
`locales/<lang>/guides.json`.

## L

### Last use

When a program was last started, from evidence labelled by source: UserAssist (Start, taskbar,
Explorer launches), Prefetch (admin only), running now; the newest change of its .exe files is
weak evidence only. A program without evidence is a removal *candidate*, never a certainty.

Where: `pcstate.programs`. Defined in: `src/benchsuite/domains/pcstate/programs_logic.py`, `userassist.py`.

### Level

Depth of a run: `quick` (health check of one PC, minutes, no large downloads), `standard` (the
reference comparison between PCs), `deep` (the same measures for longer, plus sustained loads
and large downloads: for a specific problem, limited with `--domains` or `--only`, not for an
overview). Each includes the lower ones.

Where: `--level`, run folder name. Defined in: `src/benchsuite/core/model.py` (`Level`).

## M

### Machine id

A short hash (8 hex characters) of the id the operating system keeps for its installation; with
the host name it names a PC's folder of results, `<host>-<machine id>`. One installation, one id:
two Windows on two disks of one PC are two machines. Missing when the system gives none.

Where: `run.json` `meta.platform.machine_id`, the results folder. Defined in: `src/benchsuite/core/platform.py` · folder in `core/results.py`.

### Main GPU

The GPU the tests use and the scores compare: the one chosen with `--gpu`, otherwise a discrete
GPU when the PC has one, otherwise the first the system lists. Every test uses the same one. With
`--gpu all` the other GPUs are measured too and shown apart, never in the scores.

Where: `--gpu`, `run.json` `info.gpu_tested`, `info.gpus_present`, `info.other_gpus`, report "What
was tested". Defined in: `src/benchsuite/core/gpus.py`, `core/other_gpus.py`.

### Metric

One measured quantity of a benchmark: stable `key`, unit from the units registry, direction
(`higher`/`lower` is better, or `info`), samples and their summary.

Where: report tables, `run.json` `metrics`. Defined in: `src/benchsuite/core/model.py` · units in `core/units.py`.

## N

### Noise floor

The smallest relative difference (10%) a comparison reports as a real change, together
with non-overlapping confidence intervals of the medians.

Where: comparison "≈". Defined in: `src/benchsuite/parameters/stats.py` (`NOISE_FLOOR_PCT`).

### Non-OS app (non-system app)

A running program that is not part of the operating system: on Windows an executable outside
`C:\Windows` (and Defender's folders), not a kernel pseudo-process. A heuristic stated in the
report; what it cannot classify is shown as "not classifiable".

Where: `pcstate.processes`. Defined in: `src/benchsuite/domains/pcstate/common.py`,
`process_logic.py`; folder lists in `parameters/pcstate.py`.

## P

### PC test, device test

A PC test measures the PC alone, the same way on every system (`audio.dsp_rt`: no audio device);
its numbers compare PCs and make the score. A device test measures a device the user named
(`audio.device_stream` with `--audio-device`, `audio.loopback` with `--audio-loopback`): compared
only with runs on the same device, never in a score. A real game (`gpu.frametimes`) follows the
same rule.

Where: report, comparison. Defined in: `src/benchsuite/core/model.py` (`Benchmark.scored`) ·
See: [domains](domains.md).

### Possible leftovers

Folders in AppData, ProgramData or Program Files whose name matches no installed program (name,
publisher, install folder) and that hold no running program or service. A heuristic: listed to
check by hand, never counted as reclaimable space.

Where: `pcstate.disk_usage`. Defined in: `src/benchsuite/domains/pcstate/leftovers.py`.

### Priority

How soon the system gives the processor to a program. Every test runs at normal priority, like the
programs it stands for, except the ones whose measurement needs high priority (today
`memory.latency`) and the audio threads of `audio.dsp_rt`, which work in real time as those of an
audio program do. Never the Realtime class of Windows.

Where: report (details of a test), `conditions.scheduling`. Defined in:
`src/benchsuite/core/scheduling.py`; which tests and why: `HIGH_PRIORITY_TESTS` in
`src/benchsuite/parameters/core.py`.

### Power saving of a program (EcoQoS)

Windows can slow down, by itself, the programs that seem to work in the background. The tests take
the programs they start out of it (not those they start in turn, nor those that run as
administrator); no setting of the PC changes. Not the [power mode](#power-mode).

Where: report (details of a test), `conditions.scheduling`. Defined in:
`src/benchsuite/core/scheduling.py`.

### Power mode

The Windows setting "best performance / balanced / best efficiency", separate from the power
plan, which often stays "Balanced" whatever the mode is. On Linux the firmware's platform profile.

Where: PC card, `conditions.power_mode`. Defined in: `src/benchsuite/core/power_mode.py`.

## R

### Real-time scheduling

What the system grants an audio thread so that nothing interrupts it mid-buffer: MMCSS "Pro
Audio" on Windows, SCHED_FIFO on Linux (needs an rtprio limit), the time-constraint policy on
macOS. `audio.dsp_rt` asks for it as a DAW would; a run where it was refused is another workload.

Where: `rt_priority` in `audio.dsp_rt` info, finding `audio.rt_priority_refused`. Defined in:
`native/portable/audiort_platform.h`.

### Reference run

The run that counts as 100 in the scores, one per level, saved in `.bench/config.json`. The first
full run of a level becomes it by itself and says so; `bench config reference <run>` changes it.

Where: reports. Defined in: `src/benchsuite/report/peers.py`.

### Run

One execution of `bench run`: a folder `.bench/results/<host>-<machine id>/<date>_<time>_<level>_<what>[_<label>]/`
with `run.json`, reports, logs and raw evidence.

Where: `bench runs`, `compare latest previous`. Defined in: `src/benchsuite/core/results.py` ·
See: [results format](results-format.md).

## S

### Score

100 × the geometric mean of the goodness ratios to the reference run: per benchmark, then per
domain, then overall (120 = 20% better). Never absolute. Domains about the state of the PC have
no score; the network has one but stays out of the overall score. Tests of a device the user
chose (`Benchmark.scored` False: the audio interface) are compared but count in no score.

Each test has its own score (the geometric mean of its metric ratios), shown on its row. In the
reports blue ▲ is better than the reference, orange ▼ worse, grey the same within the noise
floor (`NOISE_FLOOR_PCT`, applied to the score: an assumption, a score has no CI).

Where: report and comparison. Defined in: `src/benchsuite/report/score.py` ·
See: [decision 0004](decisions/0004-relative-scores.md).

### Status

Outcome of a benchmark: `ok`, `skipped` (precondition missing: download declined, no device),
`unsupported` (impossible on this platform/hardware), `failed` (it broke; error attached).

Where: report, `run.json`. Defined in: `src/benchsuite/core/model.py` (`Status`).

### Summary (median, CI, CV, unstable)

Statistics of a metric's samples: median (headline value), 95% confidence interval of the
median, coefficient of variation; "unstable" when CV > 5%.

Where: report "Spread". Defined in: `src/benchsuite/core/stats.py`, thresholds in `parameters/stats.py`.

## T

### Tool

An external program or data file (7-Zip, DiskSpd, a GGUF model…) pinned by version and SHA-256,
downloaded into `.bench/tools/<id>/<version>/`.

Where: `bench list`, `bench fetch`, download prompt. Defined in: `src/benchsuite/core/model.py`
(`ToolSpec`, `Asset`), `core/fetch.py`.

## U

### Use verdict

Whether a PC is enough for a use (live audio, recent games, video, local AI, programming):
suitable, borderline, not suitable, or not measured. Absolute, unlike a score, which compares two
PCs. Each limit has a published source or is real time by definition.

Where: report "What this PC is good for". Defined in: `src/benchsuite/report/uses.py`, limits in
`parameters/uses.py` · See: [decision 0007](decisions/0007-verdict-per-use.md).

## V

### Volume, what is behind it

A volume is what has a letter or a mount point. Behind it there is a physical disk, a network share,
no physical disk that the system shows (a cloud drive, a disk in memory, some encrypted containers)
or, when the system does not answer, "unknown". The type and the file system prove nothing: a cloud
drive says it is a fixed disk. The storage tests refuse a volume without a disk.

Where: `bench run --drive`, options of the app. Defined in: `src/benchsuite/core/volumes.py` (`Backing`).
