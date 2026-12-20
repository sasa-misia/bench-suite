# Known issues in dependencies and upstream

Problems found in libraries, services or upstream producers this project depends on. Agents
record them here (they do not open issues elsewhere without consent). Each has a stable id that
code comments and notes can cite.

| Id  | Where | Problem | Evidence | Impact here | Workaround / shown to users | Reported upstream |
| --- | ----- | ------- | -------- | ----------- | --------------------------- | ----------------- |
| `amd-780m-fma` | AMD driver, Radeon 780M, D3D12 (32.0.11037 and 32.0.31041) | The old `gpu.compute` FMA kernel measured 24.3 and 12.2 TFLOPS, against a theoretical 8.3 (TechPowerUp, dual issue counted). Suspected: the shader compiler drops part of the work; not proven, no AMD GPU to test on here. | Runs of 2026-12-15 on a Beelink SER8, two Windows installations | Wrong GFLOPS shown as valid | Since 0.2.4 results are checked against the CPU and timing against GPU timestamps; a measure that fails is left out with a finding. Whether the 780M now gives a plausible value is still to be confirmed by a run there | No |
