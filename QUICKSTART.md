# Quick guide

The same content, always up to date, is in the terminal: `.\bench.ps1 help`.

## 1. Start

All you need is the project folder and, the first time, an Internet connection. There is nothing to
install and no administrator rights are needed: the few tests that do need them (system
verification, driver latency) ask with the Windows prompt only for their own step, and just before
that the terminal says which program is starting and what it does; answering No skips only that test.

**With the app (Windows)**: open `bench-suite.exe`, choose the level and modules, press Start. The
first time, it downloads Python and the libraries. The exe is not signed: if Windows shows "Windows
protected your PC", choose *More info* → *Run anyway*; an antivirus may ask for confirmation. To
remove everything, delete the exe and the `bench-suite` folder beside it (the results are inside).

**From the terminal**: open it **in the project folder**.

| I want to… | Windows | Linux / macOS |
| --- | --- | --- |
| know how the PC is doing (2–3 min) | `.\bench.ps1 scan --open` | `./bench.sh scan --open` |
| check everything quickly (about 12 min) | `.\bench.ps1 run --level quick --open` | `./bench.sh run --level quick --open` |
| compare two PCs, or before/after a change | `.\bench.ps1 run --level standard --label studio --open` | `./bench.sh run --level standard --label studio --open` |
| run one module | `.\bench.ps1 run --domains audio` | `./bench.sh run --domains audio` |
| run one test | `.\bench.ps1 run --only cpu.7zip` | `./bench.sh run --only cpu.7zip` |
| see what changed | `.\bench.ps1 compare previous latest --open` | `./bench.sh compare previous latest --open` |

If PowerShell blocks scripts (it happens on a new PC), use `bench.cmd` with the same commands, for
example `bench.cmd run --level quick --open`.

### Which level

- **standard** on every PC you want to compare: it is the level for comparisons. Compare standard
  only with standard.
- **quick** for a fast check of the same PC (before/after a change): its numbers are less stable and
  are not meant to compare different PCs.
- **deep** is not needed for the overall picture: it measures the same things for longer (hours,
  large downloads). Use it for a specific problem, limited to the module you care about:
  - the PC slows down after minutes of work (heat): `run --level deep --domains cpu,gpu`;
  - rare audio crackles that show up after a while: `run --level deep --only audio.dsp_rt`;
  - 3D rendering or large local AI models as your main work: `run --level deep --domains render,ai`.

## 2. Before a run

- Close heavy programs (browser, games, Docker): the suite lists the ones using the most.
- Plug in the charger, do not use the PC during the tests, do not let it go to sleep.
- One run at a time. Ctrl+C stops it: the tests already finished are saved.

## 3. Read the results

The report is in `.bench/results/<pc-name>-<id>/<date>_<time>_<level>_<what>/report.html` (the id
tells apart two PCs with the same name). At the top are the score (100 = the reference run), the
comparison with the other PCs and the problems found, worst first, with the guide to fix them. To
choose the reference: `.\bench.ps1 config reference latest`. If a test fails, the details are in
`logs/run.log`, in the same folder.

## 4. Help in the terminal

```powershell
.\bench.ps1 help                # guide, commands and modules
.\bench.ps1 help audio          # the tests of a module
.\bench.ps1 help audio.dsp_rt   # what it measures, how long it takes, what it downloads
.\bench.ps1 help run            # every option of a command
```

Language: `--lang en` or `--lang it` on any command; `config lang it` saves it.

## 5. From a USB stick or an external disk

It works, and the suite says so at the start. To measure the PC and not the stick, the temporary
files and the tools in use go to a folder on the internal disk with an explicit name,
`bench-suite-temp-safe-to-delete-<number>`, deleted at the end. Results and downloads stay on the
stick. `--temp-dir DIR` chooses where; `--drive E` measures the stick itself.

## 6. What stays on the PC

- Everything is in `.bench/` inside the project; temporary files are in
  `.bench/temp-safe-to-delete/`, deleted at the end of every run, even a failed one.
- At the end of a run, also after an error, the folders used are listed. If one cannot be deleted,
  the suite says which, and that you can delete it by hand.
- After a sudden shutdown the next run cleans up, or `.\bench.ps1 clean` does.
- `.\bench.ps1 clean --downloads` also deletes the downloaded tools and models.
- To remove everything, delete the project folder.

The operating system keeps traces of any program it runs, and the suite cannot avoid them: event
log, Prefetch, the video driver's shader cache, the antivirus history.
