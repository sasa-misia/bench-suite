# Roadmap

What remains, in priority order, with enough context to pick each item up. Decisions:
[decisions/](decisions/README.md). Plans for multi-step items: [plans/](plans/TEMPLATE.md).

## Status (2026-12-29)

Where the work stands, to pick it up later (≤ 30 lines; history goes to `CHANGELOG.md`):

- v0.5.0: public repository (MIT), Windows app beside the terminal, verdict per use, devices chosen from a list.
  Not tried on a real Mac: system language, high priority of `memory.latency`. Effect of the new priorities on the
  numbers not measured yet: the before/after runs (2026-12-29) were on a busy PC (BASE-01).
- Base (v0.1): portable Python core (uv launcher into `.bench/`), 13 domains; scores against a reference run, guides per problem, reports
  and comparisons, agentic workflow. Domains built and checked on Windows 11 (i7-1260P laptop);
  macOS run on one Mac (2026-12-26), from the terminal; Linux only in a clean container.
- Interface localised (en, it) by catalog keys; machine pre-flight check; full run logs.
- Reviews done on methodology and silent failures; their fixes are in (comparisons refuse
  different workloads, CI of the median, series vs repeats, pinned DSP calibration, GPU
  timestamp timing, per-OS-identical memory probe).
- Development measurements were taken with several benchmarks running at once: clean reference
  runs on an idle machine come next (BASE-01).

## Backlog

One row per item, updated in the same change that starts, finishes or finds part of it. Read it
before proposing work, to avoid duplicates. Ids never change and are never reused (an area
prefix and a number: `API-03`); a duplicate shows with
`grep -oE '^\| [A-Z]+-[0-9]+' docs/roadmap.md | sort | uniq -d`. Status: `idea`, `planned`,
`in-progress`, `partial`, `blocked`, `done` — `done` only when verified, and removed once
released. A fact not verified says so.

| Id | Item | Status | Notes, plan, links |
| --- | --- | --- | --- |
| BASE-01 | Clean reference runs (quick, standard) on an idle machine, numbers checked against public references | planned | the `measurement-reviewer` agent helps |
| RUN-01 | Keep the PC awake during a run and record standby in the conditions | done | checked on Windows 11 with Modern Standby: 664 s without input, screen timeout 600 s, no standby. A real suspend (lid) and Linux/macOS not tried: PORT-01 |
| INT-01 | `integrity.system_scan` on Windows never run: now asks with the Windows prompt (0.2.7); DISM ran elevated once (standard, state read: Repairable), sfc (deep) not yet run elevated: its CBS.log lines are tested on written samples only | planned | also dpkg/rpm and csrutil on real systems |
| PORT-01 | Run the suite on Linux and macOS; fix what breaks (storage.sequential, ping parsers, zig/7zz tar.xz, Blender cache redirect) | planned | the check runs on Linux on request (`ci` label) |
| PORT-02 | ffmpeg for Linux/macOS (BtbN tar.xz builds) so `render.video_encode` is portable | idea | `tar.xz` now supported by core.fetch |
| PORT-03 | Localised Windows: English perf-counter names in `audio.dsp_rt` (PDH English API) | idea | untested on non-English Windows |
| AUD-01 | Per-driver DPC/ISR latency via ETW (LatencyMon-like) | done | `audio.driver_latency` (0.2.7), elevated through the Windows prompt; run on one PC (Hyper-V/WSL on) |
| AUD-02 | ASIO path for `audio.device_stream` (PortAudio with ASIO SDK) | done | the ASIO build of the sounddevice wheel, first choice on Windows (0.2.5) |
| AUD-04 | Verify `audio.dsp_rt` on a real Linux PC and Mac: real-time grant, timer, driver time; compare a dual-boot PC's numbers across systems | planned | compiled for both, run only on Windows; PORT-01 |
| AI-01 | `ai.whisper` (whisper.cpp speech-to-text) and image generation | idea | |
| AI-02 | `ai.llm` at quick when the model is already installed | idea | needs "optional tools" in the core |
| CPU-01 | x64 7-Zip on Windows (7za from the extra package) | idea | 7zr.exe is a 32-bit build |
| MEM-01 | SIMD reads in MemProbe (`/r:` references in `core.native.build`) | idea | |
| DEV-01 | Shorter quick level of `dev.*` (smaller source tree) if the clean run confirms > 3 min | idea | Defender/Bitdefender dominate |
| OPT-01 | `bench tune`: apply documented fixes with consent, journal, undo and before/after proof | planned | accepted in [0005](decisions/0005-optimisation-module.md) on 2026-12-15 with its four first entries; Windows first |
| SYS-01 | Detect audio interface and other devices on the same USB hub, Wi-Fi power saving and roaming options, antivirus exclusions | idea | gaps found reviewing two hand-made audio guides |
| UX-01 | Office/browser responsiveness domain | idea | |
| APP-01 | Sign the exe (SmartScreen, antivirus); build the app for Linux and macOS | idea | [0006](decisions/0006-desktop-app.md); a certificate costs money: maintainer decision |
| I18N-01 | Translate argparse's built-in messages ("usage:", "error:") | idea | gettext domain of argparse |
| AUD-03 | DSP load still drifts on hybrid laptop CPUs under background load (median ~40%, mean up to 53%) | partial | feedback loop in the audio engine (`native/portable/audiort.c`); the off-target finding reports it |

## Open questions

Decisions waiting for the maintainer, including inferred rules not yet confirmed:

- Thresholds marked "Maintainer decision 2026-12-13" in `src/benchsuite/parameters/` were chosen
  at setup. The maintainer (2026-12-15): review them with real numbers once this PC and the two
  studio PCs have their runs.
- Should a committed reference result (e.g. this laptop) ship in the repository for quick
  comparisons, or stay local only? Today results are local only.
