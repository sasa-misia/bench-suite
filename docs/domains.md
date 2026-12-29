# Domains and benchmarks

What each domain measures and which real use it stands for. `bench list` prints the live list
(with download sizes and what is already installed). Levels: Q = quick, S = standard,
D = deep (a benchmark runs at its level and above). Platforms: W = Windows, L = Linux,
M = macOS; "all" = portable.

| Benchmark | From | Platforms | Real use it stands for | Main metrics |
| --- | --- | --- | --- | --- |
| `system.inventory` | Q | all (full on W) | knowing exactly what the machine is | hardware tables, health findings (SMART, RAM speed, VBS, AV, battery, devices in error) |
| `system.settings` | Q | W | dropouts and lag caused by settings | power saving on AC, page file, two Wi-Fi or Bluetooth adapters, leftover services of another CPU vendor, "tuning" tweaks that do nothing or harm |
| `pcstate.*` | Q | W (partly L/M) | what is eating CPU, RAM and disk right now; what to clean or uninstall | background apps, startup items and boot time, reclaimable GB, health events, installed programs and last use |
| `pcstate.anomalies` | Q | all (signatures and settings: W) | is something unwanted running? | programs to check with the reasons, altered Windows settings; facts, not an antivirus verdict |
| `integrity.components` | Q | W | crashes, devices that stop working | essential files and drivers present and validly signed, volumes, PATH |
| `integrity.libraries` | Q | W | programs that do not open | shared libraries, programs whose required libraries are missing |
| `integrity.system_scan` | S | all (asks admin on W) | damaged operating system | component store, protected files (D), package files on Linux, SIP on macOS |
| `cpu.compress` | Q | all | archives, package installs, asset pipelines | zlib/xz MB/s on 1 and all cores, scaling |
| `cpu.7zip` | Q | all | standard CPU rating comparable with public results | compress/decompress MIPS 1T and nT |
| `cpu.blas` | Q | all | scientific, DSP and ML math | FP64/FP32 matmul GFLOPS 1T and nT |
| `cpu.sustained` | S | all | long renders, exports, compiles (thermal throttling) | initial vs sustained GFLOPS, drop % |
| `memory.bandwidth` | Q | all | data processing, integrated GPU, large projects | STREAM copy/scale/add/triad GB/s |
| `memory.latency` | Q | all (compared on the same system only) | games (CPU-bound), databases, compilers | L1/L2/L3/DRAM latency ns |
| `storage.diskspd` | Q | W | loading projects, games, libraries | CrystalDiskMark profiles: MB/s, IOPS, 4K latency p99/p99.9 |
| `storage.small_files` | Q | all | sample libraries, source trees, antivirus cost | create/stat/read/delete files/s |
| `storage.sequential` | Q | L, M | same as diskspd where DiskSpd does not exist | sequential MB/s (cache bypass stated) |
| `storage.sustained_write` | S | W | recording, large copies, SLC cache exhaustion | first vs post-cache MB/s, GB before the drop |
| `audio.dsp_rt` | Q | all | DAW at low buffer sizes; the PC's audio score, no device involved | deadline misses per buffer size, DSP tracks at 64/128/256, driver time per core, timer jitter |
| `audio.device_stream` | Q (with `--audio-device`) | all | the chosen interface and its driver (ASIO first) | underruns and callback jitter per buffer size; compared only on the same device, never scored |
| `audio.loopback` | Q (opt-in) | all | real round-trip latency of the interface | latency ms/samples, dropouts; never scored |
| `gpu.compute` | Q | all | GPU compute, encoders, AI | FP32 GFLOPS, memory GB/s |
| `gpu.raster` | Q | all | game-like rendering | avg fps, 1%/0.1% low, frame-time p99, stutters at 1080p (1440p/4K at S) |
| `gpu.sustained` | D | all | long gaming sessions (throttling) | fps of the first seconds and of the last half, from a cool GPU |
| `audio.driver_latency` | Q (unscored) | W (asks admin) | which driver delays audio (what LatencyMon shows) | per driver: longest DPC and ISR, count over 0.5/1/2 ms; per 2 s window: longest DPC/ISR, long ones per minute; hypervisor on or off |
| `gpu.frametimes` | Q (opt-in) | W | a real game the user runs | PresentMon fps, lows, stutters, latency; compared on the same game only, never scored |
| `render.video_encode` | Q | all | video export and streaming | x264/x265/SVT-AV1 fps, hardware encoders at 4K |
| `render.blender` | D | all | 3D rendering, comparable with opendata.blender.org | samples/min per scene, CPU and GPU |
| `data.tpch` | Q | all | SQL analytics | TPC-H 22 queries total and geometric mean |
| `data.dataframe` | Q | all | ETL with dataframes | polars stages seconds, rows/s, peak memory |
| `data.fft` | Q | all | signal and image processing | FFT GFLOPS (5·N·log2 N) |
| `data.ml` | S | all | classic ML training | HistGradientBoosting/RandomForest fit s, predict rows/s |
| `dev.filesystem_tree` | Q | all | checkout, IDE indexing, builds | extract/walk/search/compileall seconds |
| `dev.git` | Q | all | everyday git | init/add/commit/status/switch seconds |
| `dev.compile_c` | S | all | compiling C/C++ | SQLite -O2 single job, Lua parallel build, scaling |
| `ai.llm` | S | all | local AI assistants | llama-bench pp512/tg128 tokens/s on CPU and GPU (8B model at D) |
| `network.latency` | Q | all | calls, gaming | RTT, jitter, loss to router and Internet, DNS |
| `network.throughput` | Q | all | downloads, streaming, bufferbloat | down/up Mbit/s, latency under load |

The `storage` tests write on physical disks and network shares only: a cloud or virtual drive given
with `--drive` is skipped with the reason, before anything is written
([volume](glossary.md#volume-what-is-behind-it)). A folder of a real disk that a cloud program keeps
in sync is not recognised: do not point `--drive` at one.

## Which device is tested

| Device | By default | Choose another | In the report |
| --- | --- | --- | --- |
| GPU | one, the same in every test: a discrete one if there is one, else the first listed | `--gpu "part of the name"`; `--gpu all` also measures the others, out of the scores | "What was tested" lists the GPUs left out |
| Disk | the system disk | `--drive D,E` | the disks left out |
| Audio interface | none: `audio.dsp_rt` measures the PC | `--audio-device "part of the name"` | the interfaces left out |
| Network | the active connection | — | — |

Hardware video encoders are opened by maker (NVENC, AMF, QSV): with two GPUs of the same maker
ffmpeg picks one, the result says so, and a GPU that is not the main one has no video numbers. Two identical cards
cannot be told apart. The choice was tested with lists of several GPUs, not yet on a PC that has
them.

## Corrections to common assumptions

- **A single score says little.** Each domain stands for a different use; the report keeps
  them apart, and the overall score is only the summary of the domain scores, always relative to
  a named reference run ([decision 0004](decisions/0004-relative-scores.md)).
- **Synthetic CPU loops (prime sieves, naive loops) do not predict real work.** The suite uses
  real engines (7-Zip, OpenBLAS, DuckDB, zig/clang, llama.cpp, Blender Cycles, ffmpeg).
- **"Gaming performance" cannot be measured without games.** `gpu.raster` measures a game-like
  load comparably across PCs; `gpu.frametimes` measures the user's actual game with PresentMon.
- **Audio problems are usually latency spikes, not CPU power.** `audio.dsp_rt` looks at worst
  cases (p99.9, max, deadline misses) and driver time, not averages.
- **The PC and the audio interface are measured apart.** `audio.dsp_rt` runs the same engine on
  every system with no device, so it compares PCs; the interface tests run only on a device the
  user names and are compared only on the same device. To compare PCs with an interface too,
  connect the same one to each PC (a reference interface).
- **Results depend on the state of the machine** (power plan, AC/battery, antivirus, background
  apps): the report records it and `pcstate` shows what to change.
- **More domains worth adding** (backlog in the roadmap): speech-to-text (whisper.cpp), image
  generation, browser/office responsiveness.
