# 0005 — A module that changes settings, with consent

- Status: Accepted (not implemented yet: OPT-01 in the roadmap)
- Date: 2026-12-13, accepted 2026-12-15
- Decided by: the maintainer, on the agent's proposal

## Context

The suite finds problems and explains how to fix them; the user applies the fix. The maintainer
asked to study a module that applies it, "with explicit user consent". Product rule 4 says today
that benchmarks never modify system settings.

Two hand-written optimisation scripts for audio PCs, reviewed on 2026-12-13, show what goes wrong
without rules: of nine changes, four had no effect, one could make audio worse, one disabled
Windows drivers taken for leftovers; errors were hidden, nothing could be undone, nothing was
measured.

## Decision

A separate command, `bench tune`, never part of `run` or `scan`. Rule 4 becomes: "benchmarks never
modify system settings; only `bench tune` does, one change at a time, after a yes to that change".

1. **Closed list.** A change exists only as an entry in a registry: setting, documented effect
   with its source, systems where it applies, risk, how to read, write and undo it, which
   benchmark proves it. No free-form commands. A value without an authoritative source is not an
   entry.
2. **Starts from a finding.** Only changes that answer a finding of the last run are proposed;
   each guide in `report/guides.py` may name the entry that automates it.
3. **Consent per change.** Shown first: current value, new value, why, risk, restart needed. The
   default answer is no. No "yes to all", no `--yes`, nothing without a terminal.
4. **Journal before the change.** Old value (or "absent") written to
   `.bench/changes/<host>.jsonl` and flushed before writing; after it the value is read back, and
   a mismatch is a failure, said. `bench tune --undo` restores, newest first, and only if the
   current value is still ours; `bench clean` never deletes the journal.
5. **Proof.** Same benchmark before and after, on a quiet PC, compared with `report/score.py`.
   No significant gain: the tool proposes the undo.
6. **Administrator only when needed**, for a helper that accepts entry ids, not commands.

Never offered: turning off security features (memory integrity, antivirus, Windows Update),
deleting files, uninstalling programs, overclocking, BIOS, driver start types. For these the guide
explains and the user decides.

First entries, accepted by the maintainer (all documented and reversible): power plan and its PCI Express and
USB items; page file managed by Windows; MMCSS and network throttling values back to the Windows
defaults; "allow the computer to turn off this device" on USB hubs.

## Consequences

Fixes become repeatable and provable. Costs: a new class of risk (a bug changes someone's PC), so
every entry needs tests of read, write, undo and interruption on a disposable virtual machine;
Windows first. The promise "nothing outside `.bench` is changed" needs the exception written
wherever it appears (README, quick start, terminal guide).

## Alternatives considered

- Keep guides only (today): no risk, but fixes are applied by hand and rarely measured. It stays
  the default, and is enough if the module is not accepted.
- Export a script the user runs: no journal, no verification; the reviewed scripts show the result.
- Windows restore points: coarse, may be disabled, need administrator; useful as an extra only.

## Answers of the maintainer (2026-12-15)

- The exception to rule 4 is accepted, with these limits. AGENTS.md changes in the pull request
  that implements `bench tune`, not before: until then nothing changes settings.
- The four first entries are the right ones.
