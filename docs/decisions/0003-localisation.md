# 0003 — Localisation by keys and catalogs

- Status: Proposed
- Date: 2026-12-13
- Decided by: the maintainer ("code always and only in English; terminal and reports follow a
  language setting, default the system's; not hard-coded but elegant and robust")

## Context

The first version had Italian sentences in the code. The interface must work in Italian and
English now and in more languages later, without touching the code, and old results must stay
readable in any language.

## Decision

- No user-facing sentence in code: `T("key", **params)`; catalogs per language in
  `src/benchsuite/locales/<lang>/*.json` (English included), nested objects flattened to keys.
- Titles and descriptions of domains, benchmarks and tools are catalog entries derived from their
  ids, not constructor arguments.
- Texts are stored language-neutral in `run.json` and rendered when shown, so a past run renders
  in any language.
- Language: `--lang`, `BENCH_LANG`, `bench config lang`, else the OS UI language, else English.
- A test guards the catalogs: same keys and placeholders in every language, every key used in
  code exists, no unused key, no Italian text in code, every template renders.
- Logs are English, for search and support.

## Consequences

Adding a language = one folder of JSON files and one code in `i18n.SUPPORTED`. Every new text
costs one entry per language (enforced). Python's argparse built-in messages ("usage:",
"error:") stay English.

## Alternatives considered

- gettext with English source strings as message ids: still sentences in code, and fragile ids
  when the English wording changes; rejected for keys.
- Translating at write time: old runs would be frozen in one language; rejected.
