# Field guide — an agent diagnosing the PC it runs on

For an AI agent (Claude Code, Codex, any LLM with a terminal) asked to find out why **this** PC
has problems, using bench-suite as it is. The same folder goes to every PC to check, one after
the other; this guide is the same on each. You are not developing the project: the rules about
branches, pull requests and checks in [AGENTS.md](../AGENTS.md) do not apply here, and you do
not change its code.

Talk to the user in their language (the tool's own texts: `--lang it` or `--lang en`).

## Rules

1. **Read-only.** bench-suite only measures and reports. You do not change Windows settings,
   drivers, services, the registry, power plans, BIOS, programs or files outside the project
   folder. Findings *recommend*; the user decides and applies.
2. **A fix only with a yes for that fix.** If the user asks you to apply one, first show the
   current value, the new value, why, the risk and how to undo it, and write the old value down
   (in your notes file, below) before changing anything. One change, then measure again. Never
   turn off security features (antivirus, memory integrity, Windows Update) and never delete user
   files.
3. **One run at a time, and a quiet PC.** Two benchmarks at once spoil both. During a run do not
   build, index, download or run anything heavy yourself; wait for it to finish. Ask the user to
   plug in the power supply, close the DAW, browsers and games, and leave the PC alone.
4. **Never invent.** A value that was not measured is missing, not zero and not "fine". Quote
   the report: finding, evidence, threshold source. Say what you assumed and what you did not
   check.
5. **Nothing left behind.** The tool keeps everything in `.bench\` and removes its temporary
   files. Your own notes go in one file per PC, `field-notes-<PC name>.md` in the project folder
   (the PC name is the `Host` line of the report, or `$env:COMPUTERNAME`).

## Several PCs

- Every PC keeps its runs apart: `.bench\results\<PC name>-<id>\` (the id tells apart two PCs, or
  two Windows of one PC, with the same name). Never rename or merge them.
- Use the same commands on every PC, with the same level and labels (`before`, `after`), so
  their runs can be compared one with another.
- The folder can travel from PC to PC with its `.bench\` inside: the tools are not downloaded
  again, and the report of each PC also shows the latest run of the PCs already done, at the same
  level. Copying `.bench\` is optional; the results are what matters.
- The scores need a reference run (100). The one chosen on the main PC stays there; on another
  PC the first full run with no reference becomes it, and says so. Only the comparison on the
  main PC, against its reference, puts every PC on the same scale.

## Commands (Windows, PowerShell in the project folder)

If PowerShell refuses to run scripts, prefix every command with
`powershell -ExecutionPolicy Bypass -File`, as in the examples. On Linux or macOS use
`./bench.sh` with the same arguments.

| Step | Command | Time |
| --- | --- | --- |
| Check the tool | `powershell -ExecutionPolicy Bypass -File .\bench.ps1 help` | seconds |
| State of the PC: hardware, background apps, startup, space, errors in the event log | `powershell -ExecutionPolicy Bypass -File .\bench.ps1 scan --open` | 2-3 min |
| Quick check of every module | `powershell -ExecutionPolicy Bypass -File .\bench.ps1 run --level quick --label before --open` | ~15 min |
| Only real-time audio | `powershell -ExecutionPolicy Bypass -File .\bench.ps1 run --level quick --domains audio,system --label audio` | ~4 min |
| What a test measures | `powershell -ExecutionPolicy Bypass -File .\bench.ps1 help audio.dsp_rt` | seconds |
| After a change: same run, other label, then compare | `... run --level quick --label after` then `... compare previous latest --open` | |
| Saved runs; leftovers of an interrupted run | `... runs`, `... clean` | |

- The first run downloads its tools (pinned, checked, into `.bench\`): it needs Internet, and
  asks before downloads above 200 MB. Answer yes, or pass `--yes` if the user agreed.
- A few tests (`integrity.system_scan`, `audio.driver_latency`, `gpu.frametimes` when needed)
  ask for administrator rights with the Windows prompt, only for their own step; the terminal
  says just before which program runs and what it does. Tell the user to answer it: you
  cannot, and must not try. No, or no answer in 2 minutes, skips that test with the reason.
- Compare like with like: same level, both on the power supply. `standard` is the level for
  comparing PCs; `quick` is for finding problems.
- An antivirus (Bitdefender, for one) may block the small measuring programs the tool compiles:
  that test is recorded as failed with the reason, the others go on. Report it, do not add
  exclusions yourself.

## Reading the results

Each run is in `.bench\results\<PC name>-<id>\<date>_<time>_<level>_<what>[_<label>]\`:

- `report.html` / `report.md`: problems first, most severe first, each with evidence, the
  source of its threshold and a step-by-step guide (why, steps, how to undo, how to verify).
- `run.json`: every number ([format](results-format.md)). `results[].conditions` says whether a
  test ran on a busy PC (`quiet: false`), on battery or in standby: such numbers are not reliable.
- `logs\run.log`: every step, command and error. Read it when a test failed.

For audio, start from what the run measured (`audio.dsp_rt`: deadline misses per buffer size,
driver time per core, timer jitter; [what each test measures](domains.md)), then the possible
causes the report lists next to it, one at a time. That test needs no audio device and is the one
that compares PCs; its first run downloads the zig compiler (27 MB) and compiles the engine
(about 2 minutes). To test an interface too, connect it and add `--audio-device "<part of its
name>"` (its ASIO driver is used when it has one); compare such results only with the same
interface.

## What to bring back

When you are done with a PC:

1. Write `field-notes-<PC name>.md` in the project folder, in the user's language: the PC, what
   the user reported, what you ran (commands, times, whether the PC was quiet and on mains power),
   what the reports found, what was changed (with old and new values) and what was not verified.
2. Tell the user to copy back two things to the PC where the project is developed:
   `.bench\results\<PC name>-<id>\` (into the same place there) and `field-notes-<PC name>.md`.
   There `bench report latest` shows every PC side by side, scored against the same reference,
   and `bench compare <run> <run> …` compares any of them.
3. If you found a bug in bench-suite itself (a wrong number, a crash, a misleading text),
   describe it in the notes with the command and the lines of `run.log`. Do not fix it here.
