# Decisions

Architecture decision records: why a choice was made, so nobody re-litigates it without new
facts. One file per decision, `NNNN-short-title.md` from [TEMPLATE.md](TEMPLATE.md), numbered in
order, never renumbered. A decision that changes an earlier one adds a new record and marks the
old one "Superseded by NNNN".

| #                                | Decision                                                                 | Status   |
| -------------------------------- | ------------------------------------------------------------------------ | -------- |
| [0001](0001-agentic-workflow.md) | Agentic workflow: AGENTS.md as single source, pillars, parallel sessions | Accepted |
| [0004](0004-relative-scores.md) | Scores relative to a reference run, geometric means, no absolute scale | Proposed |
| [0005](0005-optimisation-module.md) | A module that changes settings, one consent per change | Accepted |
| [0006](0006-desktop-app.md) | Desktop app: a thin Rust + Slint window over the command line | Accepted |
| [0007](0007-verdict-per-use.md) | A verdict per use, with limits from published sources | Proposed |
