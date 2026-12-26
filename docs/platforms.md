# Platforms

The core, the launcher and most benchmarks are portable; Windows-only depth is marked. State of
verification as of 2026-12-26:

| Platform | Launcher | Tests (`check`) | Quick / standard run | How verified |
| --- | --- | --- | --- | --- |
| Windows 11 x64 | `bench.ps1`, `bench.cmd` | pass | 24 of 25 ok; `system.inventory` failed, fixed and re-run alone | real laptop (i7-1260P) |
| Linux x64 (Ubuntu 24.04) | `bench.sh` | `ci` label | 17 ok, 1 failed (missing `ping`, since fixed), others skipped or unsupported | clean container, before the i18n refactor; not repeated since ([how](#linux-in-a-container)) |
| macOS arm64 (macOS 27.2.1) | `bench.sh` | pass | standard: 27 ok, 10 not supported (all expected on macOS) | real MacBook Pro (M1 Pro), 2026-12-26 ([checklist](#macos-checklist)) |
| macOS x64 | `bench.sh` | types only | not run | GitHub Actions `portability` workflow |
| Linux arm64, Windows arm64 | same | not run | not run | assets pinned, never executed |

## What differs by platform

| Benchmark | Windows | Linux | macOS |
| --- | --- | --- | --- |
| `system.inventory` | full (CIM/WMI, SMART, battery, TPM) | portable subset (psutil, /proc/cpuinfo) | portable subset |
| `pcstate.processes`, `.startup`, `.disk_usage` | full | yes (autostart, systemd user units, ~/.cache…) | yes (LaunchAgents, ~/Library/Caches…) |
| `pcstate.events`, `.programs` | yes | no | no |
| `memory.latency` | C# probe (csc in Windows) | C probe built with zig cc | C probe built with zig cc |
| `storage.diskspd`, `.sustained_write` | yes | — | — |
| `storage.sequential` | — | yes (O_DIRECT) | yes (F_NOCACHE) |
| `audio.dsp_rt` | C engine built with zig cc: MMCSS, high-resolution waitable timer, DPC/ISR (PDH) | same engine, not yet run: SCHED_FIFO (needs an rtprio limit), clock_nanosleep, timer slack 1 ns, softirq/irq (/proc/stat, own metrics, no threshold) | same engine, not yet run: time-constraint threads, mach_wait_until; no driver time; not pinned |
| `audio.device_stream`, `.loopback` (only with `--audio-device` / `--audio-loopback`) | ASIO, then WASAPI | ALSA/PulseAudio via PortAudio | CoreAudio via PortAudio |
| `gpu.*` (wgpu) | D3D12 | Vulkan | Metal |
| `audio.driver_latency` | C probe built with zig cc: ETW system logger (DPC, interrupt), modules from NtQuerySystemInformation; asks admin | — | — |
| `gpu.frametimes` | PresentMon (asks admin when the user may not trace) | — | — |
| `render.video_encode` | NVENC/AMF/QSV | NVENC/QSV | VideoToolbox |
| `ai.llm` | CPU + Vulkan builds | CPU + Vulkan builds | Metal build |

## Linux in a container

A clean machine without dependencies, from Windows with Docker Desktop (performance numbers in
a container are not representative — this checks portability):

```powershell
docker run --rm -it --shm-size=2g -v "${PWD}:/src:ro" ubuntu:24.04 sh -c "apt-get update -qq && apt-get install -y -qq curl ca-certificates git >/dev/null && cp -r /src /work && cd /work && rm -rf .bench && ./bench.sh check && ./bench.sh run --level quick --yes"
```

Containers default to a 64 MB `/dev/shm`: without `--shm-size`, `memory.bandwidth` is skipped
with that reason (it needs shared memory for its worker processes).

## External drives

`core/drives.py` tells internal from external disks: Windows by drive type and bus (USB, SD,
1394, iSCSI, network), Linux by sysfs, macOS by `diskutil`. Verified on Windows (internal NVMe,
a pCloud virtual drive) and with recorded Linux paths; not on a real USB stick, Linux or macOS
machine yet. A Thunderbolt NVMe enclosure looks internal: use `--temp-dir`.

## macOS checklist

On a real Mac (Apple Silicon preferred), from the repository folder:

1. `./bench.sh check` — must pass.
2. `./bench.sh scan --open` — inventory, background apps, startup items (LaunchAgents), caches.
3. `./bench.sh run --level quick --open` — expect: `cpu.*`, `memory.*` (zig download ~50 MB,
   then the C probe compiles), `storage.small_files` + `storage.sequential`, `audio.dsp_rt` (the C engine;
   check `rt_priority.granted` in run.json), `audio.device_stream` only with `--audio-device`
   (CoreAudio; macOS may ask for microphone permission only for `--audio-loopback`), `gpu.*` on
   Metal, `render.video_encode` with `h264_videotoolbox`/`hevc_videotoolbox`, `data.*`, `dev.*`,
   `network.*`.
4. `./bench.sh run --only ai.llm --level standard --yes` — Metal build of llama.cpp, 1B model.
5. Gatekeeper: downloaded tools are not notarised; if macOS blocks one ("cannot be opened"), note
   which, run `xattr -dr com.apple.quarantine .bench/tools/<tool>` and report it in
   `docs/known-issues.md`. (Downloads made by Python's urllib normally carry no quarantine flag.)
6. Open a pull request with the run folder's `report.md` attached (not `run.json`, which holds
   the machine inventory) and the fixes.
