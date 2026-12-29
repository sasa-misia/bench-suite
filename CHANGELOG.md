# Changelog

User-visible changes, newest first. One line per change, with its PR/MR. Internal refactors and
changes to the agent workflow (logged in `docs/agents/workflow-changelog.md`) need no entry.

## 0.5.0 — 2026-12-29

- Report: **what this PC is good for**. Live audio, recent games, video, local AI and programming
  each get suitable, borderline or not suitable, from published limits and without another PC.
  Comparisons show it for every PC.
- PCs with several GPUs: every test now uses the same one (before, a test could pick another).
  `--gpu NAME` chooses it, `--gpu all` also measures the others, out of the scores; the app has the
  same choice. On such PCs, `ai.llm` and `render.*` may give different numbers than before.
- Report: "What was tested" lists the GPU, disks and audio interfaces used, and those left out.
- README, quick guide and glossary are in English. The app, the terminal and the reports stay in
  English and Italian.
- Windows: an unreadable program version was reported with an Italian word whatever the language.
- Cloud and virtual drives (Google Drive, pCloud…) are recognised: having no physical disk behind,
  they are not offered in the app and the storage tests refuse them, with the reason, because the
  test files would be uploaded. Running from such a drive, or with the temporary files on it, gives
  a warning. When the system does not say what is behind a drive, the run and the lists say so.
  Results of real disks do not change.
- Priority of the tests: high only where the measurement needs it (`memory.latency`), real time for
  the audio threads of `audio.dsp_rt` as before, normal for all the others, like the programs they
  stand for. On Windows the programs a test starts also stay out of the power saving that slows down
  background programs; no setting of the PC changes. On battery the numbers may be higher than
  before: such runs are not compared with older ones. On Linux and macOS the
  memory latency now asks for high priority (Linux often refuses it without administrator rights,
  and the run says so): when it gets it, it is not compared with older runs. The report and
  `run.json` say what each program really got. macOS not tried on a real Mac.
- Desktop app: new hand-drawn icon.
- Desktop app: new look in petrol and cream, light and dark, with a few hand-drawn touches; quiet
  background, cards that stand out, strong colour only for what is chosen; every text is easier to
  read (contrast of at least 4.5 to 1).
- Language: English first, then Italian, wherever they are listed. The app has "Auto", to follow the
  system again after a choice. On a Mac the language is the first one of System Settings (before, a
  program opened from the Finder could start in English); not tried on a real Mac.
- Desktop app: a run that was stopped says how many tests were done before the stop, no longer
  "1 of 1 tests done".
- Desktop app: everything can be used from the keyboard (Tab, Enter, Space, arrows in long
  lists), with a visible focus that stays where it is after a choice.
- Desktop app: a first start without a network says what to check, in plain words and with the
  details below; the language can be changed before the engine is ready.
- Desktop app: the audio outputs of the PC are listed in the options, to choose instead of typing a
  name (typing still works); drives show name, model and size; the GPU in use is always said;
  "Look again" finds a device plugged in later. The first page opens sooner (1.4 s instead of 3.0
  for the list of tests, on a laptop).
- `bench devices`: the GPUs, drives and audio outputs of the PC, with what to write in `--gpu`,
  `--drive` and `--audio-device`.
- Desktop app: in a small window the options and the summary are no longer cut.
- Desktop app: the details of a run read from top to bottom and follow the last line; a No before
  the start says "Not started"; opening a report that is gone says so, instead of opening another
  folder. A question about downloads says what a No does.
- Desktop app: results that cannot be read are no longer shown as "No results yet"; a run stopped
  before its first result no longer promises saved ones; a button that is switched off ignores the
  keys too.
- Desktop app: closing the window always stops the run in progress; once it had gone on unseen.

## 0.4.2 — 2026-12-26

- The desktop app no longer contains the folder names of the PC that built it.
- MIT licence. The desktop app comes with the licences of the components inside it
  (`THIRD_PARTY_LICENSES.txt` and `RUST_STANDARD_LIBRARY_LICENSES.html`, beside the exe and in its
  folder).
- Windows prompt left unanswered, or answered No: the test is skipped with that reason. An
  unanswered prompt, which Windows closes by itself after about two minutes, was a failure.
- `integrity.system_scan`: a scan not finished in time (30 minutes, 90 at deep) is skipped with
  the likely reason, Windows Update at work, and what to do; it was a failure.
- `audio.dsp_rt` on Windows, standard and deep: the audio threads were reported as "not all
  real-time" from the second repetition, though they were; the measures were right. Being part of
  what makes two runs comparable, **the audio score of Windows runs made before this version is
  not compared with new ones** at those levels: run them again. The report now also says when only
  some threads were refused.
- macOS and Linux: the report no longer gives Windows instructions or labels. Startup advice and
  state rules follow the OS (Login Items / LaunchAgents on macOS, autostart / systemd on Linux),
  the audio chains note names time-constraint or SCHED_FIFO threads instead of MMCSS (and says
  threads ran at normal priority when real-time scheduling was refused), and the Microsoft
  entries count is omitted and the classification rule label is OS-neutral where publishers
  are not read.
- macOS: `system.inventory` reads the CPU model from `sysctl machdep.cpu.brand_string`, so it
  shows "Apple M1 Pro" instead of "arm".

## 0.4.1 — 2026-12-22

- Nothing is left in the PC's temporary folder: the launchers left uv's lock files (empty) in
  `%TEMP%` at every start; now they are in `.bench/cache/tmp`.
- `bench.ps1` run from an open PowerShell window no longer changes that window's environment
  (`UV_CACHE_DIR` and others stayed set, so other programs used `.bench`).
- The browser opened by `--open` keeps the PC's own temporary folder; `bench clean` also empties
  `.bench/cache/tmp`.

## 0.4.0 — 2026-12-22

- Desktop app for Windows: one exe to choose level, modules, single tests and options, follow the
  progress, stop, open the reports, compare runs and choose the reference. It carries the whole
  suite and unpacks it into a `bench-suite` folder beside itself; tools and models are still
  downloaded when a test needs them. Built with `scripts/build_app.py`; not signed, so Windows
  or the antivirus may ask before the first start.
- For other programs: `run --events` (progress and questions as JSON lines), `list --json`,
  `runs --json`, `pc --json` ([protocol](docs/app-protocol.md)).
- `pc` checks whether the PC is ready for a run now, without starting one.
- Ctrl+C during `cpu.compress` on all cores stops at once; before, the test ran to its end first.

## 0.3.0 — 2026-12-22

Fairer comparisons. Several tests changed what they measure or record (marked *): their results
do not compare with runs of older versions, and the report says so. Run the reference again.

- Conditions decide what is compared: a performance test is left out, with the reason, when only
  one PC was on battery or when other programs used more than 20% of the CPU at its start.
- A fixed calculation of about half a second runs before every test (control measure). When two
  runs of the same PC differ in it by more than 15%, the report warns that the PC was in another
  state. The Windows power mode is recorded, shown on the PC card, and a difference is reported.
- Every score says how many tests it covers. A comparison of several PCs scores them all over
  the metrics they have in common; metrics measured on one PC only are listed. A change from
  zero (0 → 500 missed deadlines) is now among the biggest differences.
- A difference counts as real above 10%, no longer 3%: two identical runs on a laptop in use
  differ by more than that. Smaller changes need repeated runs on an idle PC.
- Ratios derived from other metrics (drop under load, speed-up on all cores) no longer count in
  the score, for older runs too: they counted the same speeds twice, or a drop of 0.2% against
  2% as ten times better.
- `gpu.frametimes` (a real game) is never scored and compares only runs of the same game *.
- `gpu.sustained` waits a minute and `cpu.sustained` half a minute, not to start hot *. `gpu.raster` and
  `gpu.sustained` compare only runs with the same timing method *.
- `storage.sustained_write` compares, drive by drive, only tests of the same length (a nearly full
  disk made it shorter, and faster) *. Storage tests refuse folders in memory (tmpfs).
- `render.video_encode` measures at least 2 seconds of steady encoding and leaves out the end of
  the pass, when the encoder only empties its queue: short passes looked 7–22% faster *.
- `cpu.compress` hands out several tasks per process (fair to CPUs with fast and slow cores) *;
  `cpu.7zip` uses the rows of one dictionary size only *; `dev.compile_c` compiles for the
  generic CPU of the architecture, not for the CPU it runs on *; latencies of `memory.latency`
  compare only between runs of the same probe *.
- `cpu.blas` says when the math library uses fewer threads than the CPU has, and is
  “unsupported”, not failed, on macOS with Apple Accelerate.
- `network.throughput` leaves out a transfer that lost a stream; `network.latency` no longer
  calls a router that ignores pings a 100% loss. `audio.loopback` compares only the same device.
- Run folders are named `<date>_<HH-MM>_<level>_<what>[_<label>]`, e.g.
  `2026-12-22_10-30_quick_completa_studio`; a label equal to the level is no longer repeated.
  Older folders keep their name and are still read.
- `bench.sh` downloads with `wget` when `curl` is missing (Ubuntu desktop).

## 0.2.7 — 2026-12-21

- New test `audio.driver_latency` (Windows, quick and up, not scored): which driver runs too
  long. A kernel trace (ETW) of every DPC and interrupt for 10/30/120 s gives, per driver, the
  longest run and how many passed 0.5, 1 and 2 ms, and per 2 s window the longest DPC and ISR
  (the first second after the prompt is left out). Findings name a driver above 0.5 ms with a
  step-by-step guide, say when the slowest module only hosts other drivers (Wdf01000, ndis,
  storport) and when the hypervisor is on (Hyper-V, VBS, WSL: compare only with PCs where it
  is on too). A small C probe compiled on the PC, no LatencyMon to install.
- Tests that need administrator rights ask for them with the Windows prompt, only for their
  own step: the driver trace, the full system verification (DISM, and sfc at deep, one prompt)
  and PresentMon when this user may not trace. Just before the prompt the terminal says that
  bench-suite asks, which program runs, what it does and for how long, and which publisher the
  prompt will show, read from the program's signature (“Unknown” for the probes compiled on the
  PC). No, or no answer in 2 minutes, skips that test with the reason; the run goes on. The
  plan at the start lists the tests that will ask.
- New unit `/min` (events per minute).

- Reports and comparisons are dashboards. At the top: the score, this PC's card (hardware,
  mains or battery, busy tests, standby, failed tests, worst problems) and every PC side by
  side: one bar per PC for the overall score, then a compact grid of numbers per module, blue
  ▲ better, orange ▼ worse, grey within the 3% noise. The reference PC is a row of its own and
  the run report shows up to 8 other PCs (it says how many it leaves out).
- Each test is one row (name, two headline values, its score); metrics, description, raw facts
  and tables open on click. Long texts of a test (assumptions, conventions) become a list,
  not a line of text. Problems are compact cards: evidence and the step-by-step guide fold.
- The comparison shows a card per PC (name, run, CPU, GPU, RAM, system, conditions, score,
  worst problems), the biggest differences of each PC, and every test not compared with the
  reason, including tests measured on one PC only. Runs of other PCs that cannot be read are
  counted in one line, the list folded, with short paths.
- One page, no downloads, light and dark theme, printable (folds print open). New unit
  `MT/s` for memory speed. (#10)

## 0.2.6 — 2026-12-20

- Help, README and quick guide say which level to run: `standard` on every PC to compare,
  `quick` for a quick check of one PC (10-15 minutes, measured on four PCs), `deep` only for a
  specific problem (slowdowns under sustained load, rare audio dropouts), limited with
  `--domains` or `--only`. The README no longer gives standard as 20-40 minutes: no full
  standard run has been timed yet, the plan at the start shows the estimate.

## 0.2.5 — 2026-12-20

- `audio.dsp_rt` runs the same engine, written in C and built with zig, on Windows, Linux and
  macOS: the same DSP load, pacing and statistics everywhere, so PCs compare even across systems.
  It is compiled for the baseline CPU of each architecture, without fused multiply-add and with
  no C library call in the timed code, so every PC runs the same instructions. The first run
  downloads zig (26.6 MB) and compiles the engine (about 2 minutes, once). The result says which
  real-time scheduling the system granted (Windows MMCSS, Linux SCHED_FIFO, macOS time
  constraint) and warns when it was refused; a run without it is not compared with one with it.
  Driver time per core: Windows DPC/ISR (with its thresholds), Linux softirq/irq (own metrics,
  no threshold: another quantity), none on macOS. Linux and macOS: compiled, not yet run on a
  real machine. Older `audio.dsp_rt` results (the C# engine) are not compared with new ones.
- Portable C probes (also `memory.latency` on Linux and macOS) are built for the baseline CPU
  of the architecture, not for the CPU of the PC that builds them: a `.bench` folder carried to
  another PC no longer reuses code tuned for a different CPU.
- The audio score of a PC comes only from `audio.dsp_rt`. `audio.device_stream` runs only on a
  device named with `--audio-device`, uses its ASIO driver when it has one, is compared only on
  the same device and counts in no score; the same for `audio.loopback`.
## 0.2.4 — 2026-12-20

- `gpu.compute` checks its results against the CPU and its timing against the GPU's own
  timestamps: a measure that fails a check is left out with a finding saying why, not shown as
  a number. A Radeon 780M had shown 12 and 24 TFLOPS, two to three times its theoretical
  maximum. Both kernels changed (independent FMA chains, a copy of real data instead of zeros),
  so older `gpu.compute` results are not compared with new ones.
- Tests no longer depend on whether the PC running them is on battery.

## 0.2.3 — 2026-12-15

- Each PC keeps its own results folder, `<host>-<machine id>`: two installations named "studio"
  and "Studio" shared one folder, as Windows ignores case. Older runs stay where they are.
- Comparisons name every run apart: labels repeated on several PCs get the PC name.
- Audio tests are scored only between runs on the same device (by the name Windows gives it):
  the speakers of one PC were scored against the HDMI audio of another.
- `audio.dsp_rt`: the probe has time for the deep level (it stopped at 900 s on a 16-core laptop).
- `render.video_encode`: a pass too short for a steady rate on a fast PC is repeated with more
  frames instead of failing.
- The message for too little free space says the safety margin; the audio advice names the CPU
  frequency settings of both Intel and AMD.
- Field guide for an AI agent that diagnoses the PC it runs on, also several PCs one after the
  other: what to run, rules, what to bring back ([docs/field-guide.md](docs/field-guide.md)).

## 0.2.2 — 2026-12-15

- A laptop on battery is said before the run and at each test it affects; such a run does not
  become the reference by itself.

## 0.2.1 — 2026-12-13

- The PC and its screen stay on during a run; nothing is configured and the request ends with
  the run. If the PC goes to standby anyway (lid, power button), the tests it touched are marked,
  left out of scores and comparisons, and the run does not become the reference.

## 0.2.0 — 2026-12-13

- New report page: overall score and score per module against a reference run (= 100), the other
  PCs side by side, problems first. `bench config reference <run>` chooses the reference; the
  first full run of a level is used otherwise. Comparisons use the same scores (they replace the
  per-domain indexes).
- Step-by-step guides for every problem found: why, what to do, how to go back, how to verify.
- New test `system.settings`: power saving, page file, duplicate adapters, leftover services and
  "tuning" tweaks that do nothing or make audio worse.
- `--help` works everywhere: `bench --help`, `bench run --help`, `bench audio --help`.
- The project is now called **bench-suite** (it was bench-test): repository, Python package and
  texts. Runs saved before keep working.

- New module `integrity`: system files, drivers, shared libraries, dependencies of the installed
  programs, full system verification (as administrator). New test `pcstate.anomalies`: unusual
  processes and altered Windows settings. Both only report.
- Nothing left on the PC: temporary files in one clearly named folder, removed after every run
  (also after errors), reported at the end; `bench clean` for interrupted runs.
- Running from a USB stick or external drive is announced and works on the internal disk, so the
  results measure the PC; `--temp-dir` to choose the folder.
- `bench help [command|module|benchmark]` and a quick guide ([QUICKSTART.md](QUICKSTART.md)).

## 0.1.0

- First version of bench-suite: portable launcher (uv, Python and every tool downloaded into
  `.bench/`), 12 domains and 35 benchmarks and diagnostics (system and hardware report, PC state and
  cleanup, CPU, memory, storage, real-time audio, GPU/gaming, rendering/video, data, programming,
  local AI, network), repeated measurements with confidence intervals, HTML/Markdown reports,
  A/B comparisons with per-domain indexes, `bench scan`.
- Interface in English and Italian (`--lang`, `bench config lang`, default: the system language);
  past runs can be re-rendered in any language.
- Machine check before every run (free RAM, CPU load, biggest consumers, what to close) and a
  complete per-run log (`logs/run.log`).
