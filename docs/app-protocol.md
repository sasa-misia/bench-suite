# App protocol

How the desktop app (`native/app`, Rust + Slint) drives the engine. The app has no benchmark
logic: it starts the same command line a person uses and reads JSON. Anything the app can do, a
script can do with the same commands. Why it is built so: [0006](decisions/0006-desktop-app.md).

## Reading

| Command | Answer |
| --- | --- |
| `list --json` | version, language, PC, drives (paths only, kept for the app 0.4.2: use `devices`), levels, MB still to download by tool, modules with their tests (minutes, tools and downloads per level; the option a test needs; if it asks for administrator rights) |
| `devices --json` | what the options can be pointed at: `gpus` (names, the main one first), `drives` (`path`, `name`, `model`, `size_gb`, `backing`: `disk`, `network`, `no_disk` for cloud and virtual drives, `unknown`), `audio_outputs` (`value` for `--audio-device`, `null` when its name does not tell it apart from another; `name`, `host_api`). Each is `found`, a list, or `null` with the reason in `error`. Takes some seconds, so the app asks after its first page is there, and again on request. With an ASIO driver installed, listing loads it: no stream is opened |
| `runs --json` | saved runs, newest first (folder, host, level, label, results, report, if it is the reference), and those that cannot be read, with the reason |
| `pc --json` | is the PC ready now: state, free memory, busy CPU, battery. Takes some seconds |

`null` means "not known", never zero.

## Running: `run … --events`

One JSON object per line on the standard output, with its kind in `event`:

| Event | Fields | When |
| --- | --- | --- |
| `say` | `text` | every line the terminal would show |
| `ask` | `text` | a yes/no question; the run waits for the answer |
| `plan` | `folder`, `tests` (`id`, `title`) | the tests that will run, in order |
| `test_start` | `id`, `i`, `total`, `remaining_min` | `remaining_min` is `null` without an estimate |
| `test_done` | `id`, `status`, `reason`, `seconds` | |
| `report` | `report`, `folder` | the report is written |
| `end` | `code` | last line, also after an error or a crash (its traceback is on stderr); the exit code (3: nothing was run, because of a No to a question asked before the start). Wrong arguments stop before any event |

On the standard input the app writes `yes` or `no` after an `ask` (anything else is a no) and
`stop` at any time.

- **The end of the input is a stop**: if the app closes or crashes, the run stops too.
- A stop is a Ctrl+C for the whole process group: finished tests are saved, temporary files
  removed. Programs that do not end by themselves are closed after `STOP_GRACE_S`.
- So the engine needs **its own console** (Windows, hidden) **or its own process group**
  (elsewhere): otherwise the Ctrl+C reaches the caller too.

A new event or field is not a breaking change: readers ignore fields
they do not know, and the app shows an event of an unknown kind as a line of text. The exe carries
the engine of its own version; next to a clone it uses the clone.

## Files of the exe

- In the repository (beside `bench.ps1` or in `dist/`), or beside a `bench-suite` folder that it
  did not create: it uses that copy and never writes over it.
- Elsewhere it unpacks the project into `bench-suite/` beside the exe. `.app-version` marks the
  folder as the app's; a newer exe replaces the program, never `.bench` (results,
  downloads), and not while another window or a run is using it (`.app-lock`, `.bench/run.lock`).

## Building

```powershell
.bench\venv\Scripts\python scripts/build_app.py --check   # tests of the app
.bench\venv\Scripts\python scripts/build_app.py --pages X # every page as a picture in folder X
.bench\venv\Scripts\python scripts/build_app.py           # dist\bench-suite.exe
```

The build also writes `THIRD_PARTY_LICENSES.txt` and `RUST_STANDARD_LIBRARY_LICENSES.html`, beside
the exe and inside it: publish them together. It stops when a crate has a licence not allowed in `scripts/licenses.py`, or no text
(add it to `native/app/licenses/`).

The exe carries only files that git tracks: `git add` new ones first. Rust, the crates and the build stay in `.bench/`. The first build takes several minutes. The
check command does not build the app: run `--check` when `native/app` changes. Texts are in
`locales/<lang>/app.json`; `tests/test_i18n.py` guards the keys the app uses.
