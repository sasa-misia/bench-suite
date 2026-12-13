"""External tools and models of the `ai` domain, pinned by version and SHA-256.

llama.cpp builds: release b13171 (https://github.com/ggml-org/llama.cpp/releases/tag/b13171),
SHA-256 = the GitHub release asset `digest`. Models: GGUF files from Hugging Face, pinned to a
repository commit; SHA-256 = the LFS object id from the HF API (`/api/models/<repo>/tree/main`).
"""

from __future__ import annotations

from benchsuite.core.model import Asset, ToolSpec

CPU_ID = "llamacpp-cpu"
GPU_ID = "llamacpp-gpu"
MODEL_1B_ID = "llama-3.2-1b-q4km"
MODEL_8B_ID = "llama-3.1-8b-q4km"

_TAG = "b13171"
_BASE = f"https://github.com/ggml-org/llama.cpp/releases/download/{_TAG}/llama-{_TAG}-bin-"
_TAR_ENTRY = f"llama-{_TAG}/llama-bench"  # Linux/macOS archives have a top folder


def _zip(name: str, sha256: str, size_mb: float) -> Asset:
    return Asset(f"{_BASE}{name}.zip", sha256, size_mb, "zip", "llama-bench.exe")


def _tar(name: str, sha256: str, size_mb: float) -> Asset:
    return Asset(f"{_BASE}{name}.tar.gz", sha256, size_mb, "tar.gz", _TAR_ENTRY)


# macOS builds include the Metal backend: the same archive serves the CPU run (-ngl 0) and the
# GPU run (-ngl 99), so it appears in both tools.
_MAC_ARM = _tar(
    "macos-arm64", "2aabc6be47f7287c30c734c6af2118a765b8e1db17bde84af3a34c134561d84b", 17.3
)
_MAC_X64 = _tar(
    "macos-x64", "bae9cd399cb4d676a85c736edbc7c0ef4e186a5be615efd0b8d17bdaaff04b86", 12.9
)

LLAMA_CPU = ToolSpec(
    id=CPU_ID,
    version=_TAG,
    homepage="https://github.com/ggml-org/llama.cpp",
    license="MIT",
    assets={
        "windows-x86_64": _zip(
            "win-cpu-x64", "5d91f747a77f5418ba825ec7f6b7a51c31fdbada720a51ad6ba3c3982525fbef", 25.7
        ),
        "windows-arm64": _zip(
            "win-cpu-arm64",
            "ce9979d10ef19cda45ffcec16fe32ccb390ab25b3316ddf2ccf4246cbbd12c98",
            13.7,
        ),
        "linux-x86_64": _tar(
            "ubuntu-x64", "9dfd06783e12d2d03db426fa77497f380acea847b8b3ce1c24b9d6b11b401e9b", 23.9
        ),
        "linux-arm64": _tar(
            "ubuntu-arm64", "3e4742f96a224d3e28f5eddb9e35dbe69927e63f9abde50fd42231038c4e237d", 19.5
        ),
        "darwin-arm64": _MAC_ARM,
        "darwin-x86_64": _MAC_X64,
    },
)

LLAMA_GPU = ToolSpec(
    id=GPU_ID,
    version=_TAG,
    homepage="https://github.com/ggml-org/llama.cpp",
    license="MIT",
    assets={
        "windows-x86_64": _zip(
            "win-vulkan-x64",
            "71436f810fce3195ce5f90603184cc14da31f5401c60d1624ef8c723ff74a0cd",
            39.0,
        ),
        "windows-arm64": _zip(
            "win-vulkan-arm64",
            "4c2ad3b5f810514ab27c8ff7de22aa9d43df7abda6717867481056d79605c225",
            26.5,
        ),
        "linux-x86_64": _tar(
            "ubuntu-vulkan-x64",
            "40233e459624654c2d05cc4e43df51c3072be4ac255e3d83e69380fe1a2708b0",
            36.9,
        ),
        "linux-arm64": _tar(
            "ubuntu-vulkan-arm64",
            "ca976ee4314b0555021d4592864b46f0529731bb13defbcd88d3b035d03c139f",
            29.7,
        ),
        "darwin-arm64": _MAC_ARM,
        "darwin-x86_64": _MAC_X64,
    },
)

_HF = "https://huggingface.co/bartowski"
_1B_FILE = "Llama-3.2-1B-Instruct-Q4_K_M.gguf"
_8B_FILE = "Meta-Llama-3.1-8B-Instruct-Q4_K_M.gguf"

MODEL_1B = ToolSpec(
    id=MODEL_1B_ID,
    version="067b946c",  # HF commit of bartowski/Llama-3.2-1B-Instruct-GGUF
    homepage="https://huggingface.co/bartowski/Llama-3.2-1B-Instruct-GGUF",
    license="Llama 3.2 Community License",
    assets={
        "any": Asset(
            url=f"{_HF}/Llama-3.2-1B-Instruct-GGUF/resolve/"
            f"067b946cf014b7c697f3654f621d577a3e3afd1c/{_1B_FILE}",
            sha256="6f85a640a97cf2bf5b8e764087b1e83da0fdb51d7c9fab7d0fece9385611df83",
            size_mb=807.7,
            kind="file",
            entry=_1B_FILE,
        ),
    },
)

MODEL_8B = ToolSpec(
    id=MODEL_8B_ID,
    version="bf5b95e9",  # HF commit of bartowski/Meta-Llama-3.1-8B-Instruct-GGUF
    homepage="https://huggingface.co/bartowski/Meta-Llama-3.1-8B-Instruct-GGUF",
    license="Llama 3.1 Community License",
    assets={
        "any": Asset(
            url=f"{_HF}/Meta-Llama-3.1-8B-Instruct-GGUF/resolve/"
            f"bf5b95e96dac0462e2a09145ec66cae9a3f12067/{_8B_FILE}",
            sha256="7b064f5842bf9532c91456deda288a1b672397a54fa729aa665952863033557c",
            size_mb=4920.7,
            kind="file",
            entry=_8B_FILE,
        ),
    },
)

MODELS = {MODEL_1B_ID: MODEL_1B, MODEL_8B_ID: MODEL_8B}
