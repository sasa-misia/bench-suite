# Known issues in dependencies and upstream

Problems found in libraries, services or upstream producers this project depends on. Agents
record them here (they do not open issues elsewhere without consent). Each has a stable id that
code comments and notes can cite.

| Id  | Where | Problem | Evidence | Impact here | Workaround / shown to users | Reported upstream |
| --- | ----- | ------- | -------- | ----------- | --------------------------- | ----------------- |
| `av-blocks-probes` | Antivirus (Bitdefender, others) on Windows | A freshly compiled, unsigned probe exe (`native/`) may be blocked or quarantined | Seen with the C# audio probe on 2026-12-13 | The benchmark that needs it fails with the reason | Add an exclusion for `.bench\tools` or run without the probe; since 0.2.5 the audio engine has no in-PowerShell fallback | No |
