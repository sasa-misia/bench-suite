# Workflow changelog

Every change to how agents work here — rules, agents, skills, adapters, the project tool —
newest first, with what triggered it. Pillar changes also get an ADR.

| Date     | Trigger       | Change          | Files    |
| -------- | ------------- | --------------- | -------- |
| 2026-12-28 | maintainer: the repository is in English, before going public | README and every document in English (it was: README in Italian); the language guard covers every tracked file, not only `src/` | AGENTS.md, i18n.md, tests/test_i18n.py |
| 2026-12-13 | maintainer: Actions minutes are limited | CI only on request (`ci` label or by hand), Linux only; types checked for the three systems locally | check.yml, scripts/check.py, process.md, AGENTS.md |
| 2026-12-13 | initial setup | AGENTS.md, CLAUDE.md adapter, .agents/ (change-reviewer, measurement-reviewer, silent-failure-hunter; ship-change, retrospective, evolve-workflow), scripts/agents.py, scripts/conventions.py (+ baseline), scripts/check.py, GitHub PR template and CI (Windows + Linux) | ADR 0001 |
