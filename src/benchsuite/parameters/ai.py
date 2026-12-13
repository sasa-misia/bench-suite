"""Parameters of the local AI domain (`ai`): llama.cpp `llama-bench`."""

# Test sizes: prompt processing of 512 tokens (pp512) and generation of 128 tokens (tg128),
# llama-bench's defaults and the pair used by the community comparisons (llama.cpp GitHub
# discussions "Performance of llama.cpp on Apple Silicon / Vulkan / CUDA", #4167, #10879).
PROMPT_TOKENS = 512
GEN_TOKENS = 128

# Repetitions of each test inside one llama-bench call (`-r`); every repetition is a sample.
# llama-bench default is 5. ≥ 3 at standard (contract).
REPETITIONS = {"quick": 3, "standard": 5, "deep": 5}

# Models per level (tool ids of ai/tools.py). The 1B model is the standard comparison; the 8B
# is the size most community llama-bench tables report (Llama 3.1 8B Q4_K_M).
MODELS = {
    "quick": ("llama-3.2-1b-q4km",),
    "standard": ("llama-3.2-1b-q4km",),
    "deep": ("llama-3.2-1b-q4km", "llama-3.1-8b-q4km"),
}

# GPU run: every layer offloaded (`-ngl 99` is the usual "all layers" value; Llama 3.1 8B has
# 33 offloadable layers). CPU run: `-ngl 0`.
GPU_LAYERS_ALL = 99
CPU_LAYERS = 0

# Memory needed to run a model ≈ file size × MODEL_MEMORY_FACTOR + MODEL_MEMORY_MARGIN_MB
# (weights are mmapped whole; KV cache of 640 tokens and compute buffers are a few hundred MB
# for these models: llama-bench verbose log, 2026-12-13). Maintainer decision 2026-12-13.
MODEL_MEMORY_FACTOR = 1.1
MODEL_MEMORY_MARGIN_MB = 1024.0

# Timeout of one llama-bench call, seconds (8B on a slow CPU: 5 × (pp512 + tg128) ≈ 10 min).
BENCH_TIMEOUT_S = 1800.0
LIST_TIMEOUT_S = 60.0

# Finding: the GPU path is "slower" when its median is below the CPU median by more than this
# share (beyond run-to-run noise, see parameters/stats.py NOISE_FLOOR_PCT).
GPU_SLOWER_PCT = 5.0
