# Changelog

User-visible changes, newest first. One line per change, with its PR/MR. Internal refactors and
changes to the agent workflow (logged in `docs/agents/workflow-changelog.md`) need no entry.

## Unreleased

- First version of bench-test: portable launcher (uv, Python and every tool downloaded into
  `.bench/`), 12 domains and 35 benchmarks and diagnostics (system and hardware report, PC state and
  cleanup, CPU, memory, storage, real-time audio, GPU/gaming, rendering/video, data, programming,
  local AI, network), repeated measurements with confidence intervals, HTML/Markdown reports,
  A/B comparisons with per-domain indexes, `bench scan`.
- Interface in English and Italian (`--lang`, `bench config lang`, default: the system language);
  past runs can be re-rendered in any language.
- Machine check before every run (free RAM, CPU load, biggest consumers, what to close) and a
  complete per-run log (`logs/run.log`).
