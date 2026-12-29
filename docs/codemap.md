# Code map — where to look, what to reuse

The short, hand-written part of the map: the shared building blocks a change must reuse instead
of copying, and the files many changes touch. For every source file with its one-line purpose,
run `agents codemap` (generated on demand, never committed).

## Reuse before writing

A second implementation of one of these is a bug waiting to happen (two rules that drift apart).
Add a row whenever a shared building block appears.

| Need | Use |
| --- | --- |
| Repeat a measurement, summary statistics, compare two runs | `Context.repeat` (`core/context.py`), `core/stats.py` |
| Repeat a pass with several timed stages; time a call; peak RSS | `core/timing.py` (`repeat_stages`, `timed`, `PeakRss`) |
| Per-level parameter | `ctx.param(TABLE)` with tables in `parameters/<domain>.py` |
| Run an external program (timeout, log, error with context) | `core/proc.py` (`run`, `powershell_json`) |
| Compile and run a C# probe on Windows | `core/native.py` (`build`, `run_json`) |
| Download a pinned tool or model | `ToolSpec`/`Asset` in the domain + `ctx.tools.path(id)`; downloads the bench does itself: `Benchmark.self_download_mb` + `ctx.downloads_approved` |
| Delete a scratch tree (read-only files included) | `core/files.py` (`remove_tree`) |
| Temporary space; a folder outside `.bench` | `ctx.work_dir`; `core/footprint.py` (`outside_folder`), never `tempfile` on another path |
| Priority and power saving of the programs of a test: which need high priority, what they got | `core/scheduling.py` (`needed`, `adopt`, `adopt_workers`), `HIGH_PRIORITY_TESTS` in `parameters/core.py` |
| Keep the PC awake, seconds in standby | `core/awake.py` (`keep`, `standby_since`), `conditions.was_in_standby` |
| Is there a physical disk behind a drive, or a cloud; the drives of the PC with name and size | `core/volumes.py` (`backing`, `mounted`) |
| Is a folder on an internal or external disk | `core/drives.py` (`drive_kind`) |
| Which GPU to test, finding it in a tool's list; the same device under another name | `ctx.gpu` (`core/gpus.py`), `Benchmark.per_gpu`; `core/names.py` |
| Terminal help | `cli_help.py`, texts in `guide.*` |
| Units and their display | `core/units.py` (`check_unit`, `format_value`) |
| Catalog text that varies by OS (base key or `_linux`/`_darwin` suffix) | `core/i18n.py` (`platform_text`, `platform_key`) |
| Report building blocks (tables, page, severity icon, chips, folds, info tables); look of the pages | `report/blocks.py` (`chip`, `fold`, `kv_grid`), `report/render.py` (`info_tables`); `report/style.py` |
| Who a PC is (hardware, power, load, worst problems) and its card | `report/pcs.py` (`summary`, `card`) |
| Scores of several PCs side by side (ranking, module grid, colour tone) | `report/matrix.py` (`Entry`, `ranking`, `score_matrix`, `tone`) |
| Is a PC enough for a use; devices tested and left out | `report/uses.py` with `parameters/uses.py`; `report/devices.py` |
| Problem cards and guides in Markdown | `report/problems.py` |
| Compare runs, scores | `report/score.py` (`deltas`, `scores`, `bench_scores`) |
| Reference run, one complete run of each other PC | `report/peers.py` |
| Advice for a finding | `report/guides.py` + `fix.*` in `guides.json` (a test asks for one per finding id) |
| Saved settings (`.bench/config.json`) | `core/config.py` |
| Storage targets and scratch folders on a drive | `domains/storage/targets.py` |
| Hardware facts already collected | `RunRecord.machine` (output of `system.inventory`) |
| Bounded folder size scan (caps, partial = lower bound) | `domains/pcstate/scan.py` (`walk_size`, `measure_paths`) |
| Installed programs, file publishers (Windows) | `domains/pcstate/installed.py` (`read_uninstall`), `common.file_publishers` |
| Digital signature of files (Windows) | `core/signatures.py` (`read`) |
| Arrays and module path of Windows PowerShell | `core/proc.py` (`as_list`, `windows_powershell_env`) |
| Compile a portable C probe | `core/native.py` (`build_c`, zig as an `os_tools` entry of the benchmark) |
| Text, yes/no questions and progress for the terminal or the app | `cli_output.py` (`Terminal`, `JsonLines`), never `print`/`input` in a run |
| What `--gpu`, `--drive`, `--audio-device` can point at on this PC | `device_list.py` (`read`), `domains/audio/devices.py` (`outputs`); in the app `src/devices.rs` |
| Data for the app (tests, runs, PC state) | `app_data.py`; [app protocol](app-protocol.md) |
| App window: colours, texts, buttons; mouse and keyboard of a control; test a page without a screen; see every page as a picture | `native/app/ui/theme.slint` (`Theme`, `Action`, `Entry`, `Press`), `handmade.slint` (`Rule`, `Cutout`, `Waiting`); `native/app/src/window_tests.rs`; `scripts/build_app.py --pages FOLDER` (`controller/gallery.rs`) |
| Run one program as administrator (Windows prompt), read its JSON | `core/elevate.py` (`run_as_admin`, `run_json_as_admin`) |

## Hot spots (touched by most changes)

Claim one on the board before editing (`agents claim <slug> <you>`), keep the edit to your own
paragraph, rebase early ([parallel work](agents/parallel-work.md)).

| File                       | Why it is hot                         |
| -------------------------- | ------------------------------------- |
| `CHANGELOG.md`             | every user-visible change adds a line |
| `docs/roadmap.md` (Status) | every finished step updates it        |
| `src/benchsuite/core/units.py` | every new unit is appended here |
| `src/benchsuite/core/model.py`, `core/runner.py` | shared contract of every benchmark |
| `docs/domains.md` | every new or changed benchmark |

## Large files

Read the part you need (search first, then a line range); split them along their seams when a
change makes them grow.

- `scripts/agents.py` (≈ 790 lines): the project tool, one file by design (copied from the
  setup skill).
