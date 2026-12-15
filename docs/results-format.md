# Results format

Where results go and what `run.json` contains. The writer and reader are
`src/benchsuite/core/results.py`; the schema version is `RESULT_SCHEMA` in
`src/benchsuite/parameters/core.py`.

## Folders (all under the git-ignored `.bench/`, or `$BENCH_HOME`)

```
.bench/results/
  index.jsonl                                  one line per run (host, label, level, statuses)
  <host>-<machine id>/                          one folder per PC (`<host>` alone before 0.2.3)
    2026-12-13_144615_standard_studio-pc/      <date>_<time>_<level>[_<label>]
      run.json                                 the record (below), rewritten after each benchmark
      report.html                              self-contained report (open in any browser)
      report.md                                same content in Markdown
      logs/run.log                             every step, conditions, commands, downloads, tracebacks
      raw/<benchmark-id>/                      tool outputs and curves (evidence)
  _comparisons/<date>_<time>_<A>_vs_<B>/       comparison.html / comparison.md
```

`.bench/config.json` holds the saved settings: `lang`, and `reference` (one run per level, as
`<PC folder>/<run>`), written by `bench config`.

The PC folder is `<host>-<machine id>`: the host name alone is not enough, because two PCs may
share it and Windows ignores case. The machine id is the first 8 hex characters of the SHA-256
of the id the system keeps for its installation (Windows `MachineGuid`, Linux `/etc/machine-id`,
macOS `IOPlatformUUID`); the raw id is never stored. Two Windows on two disks of one PC are two
machines. When the system gives no id, the folder is `<host>` and the run says so. Runs older
than 0.2.3 stay in `<host>/`; a folder named exactly like this PC's host is taken as this PC. Scores are computed when a report is written, never
stored in `run.json`.

## run.json

```jsonc
{
  "meta": {
    "schema": "2.0", "tool_version": "0.1.0", "run_id": "<folder name>",
    "label": "", "level": "quick|standard|deep", "host": "…",
    "started_at": "ISO 8601 with offset", "finished_at": "…", "complete": true,
    "platform": { "os": "windows", "arch": "x86_64", "is_admin": false, "logical_cpus": 16,
                  "machine_id": "26400d8c" or null, … },
    "options": { "drives": [], "audio_loopback": false, … },   // CLI choices
    "selection": ["system.inventory", "cpu.compress", …]
  },
  "results": [{
    "bench_id": "cpu.compress", "domain": "cpu",
    "status": "ok|skipped|unsupported|failed", "reason": "why, when not ok",
    "metrics": [{
      "key": "zlib_1t", "title": {"key": "cpu.compress.metric.zlib_1t", "params": {}},
      "unit": "MB/s", "better": "higher|lower|info",
      "samples": [ … ],
      "summary": { "n": 5, "median": …, "mean": …, "stdev": …, "cv_pct": …,
                   "ci_low": …, "ci_high": …, "ci_coverage": 0.9375,   // CI of the median
                   "min": …, "max": …, "p05": …, "p95": …, "series": false },
      "note": ""
    }],
    "info": { "workload": { … }, … },   // workload parameters + facts that explain the numbers
    "findings": [{ "id": "…", "severity": "info|warning|critical", "area": "<domain id>",
                   "message": {"key": "…", "params": {…}}, "evidence": …, "recommendation": …,
                   "source": … }],
    "started_at": "…", "duration_s": 12.3,
    "conditions": { "background_cpu_pct": 3.1, "quiet": true, "on_battery": false,
                    "standby_s": 0.0, … }  // seconds in standby during the test; null = unknown
  }]
}
```

## Texts

User-facing texts are stored language-neutral: `{"key": "<catalog key>", "params": {…}}`
(a plain string is data, shown verbatim). The report renders them in the current language, so
`bench report <run> --lang en` re-renders any run ([i18n](i18n.md)).

## Compatibility

- Metric `key`s and units are stable: comparisons match metrics by benchmark id + key + unit.
- A change that renames or re-defines a metric is a minor version with a CHANGELOG note; a change
  that makes old `run.json` unreadable bumps the schema major (old runs are then refused with
  a clear message, never misread).
