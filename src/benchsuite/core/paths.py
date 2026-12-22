"""Layout of the local, git-ignored `.bench/` folder. Everything downloaded or produced lives here.

.bench/
  tools/<tool-id>/<version>/      verified, extracted tools and models
  cache/downloads/                partial and finished downloads
  cache/tmp/                      TEMP of the launcher: uv's empty lock files
  temp-safe-to-delete/            temporary files of the running benchmark (deleted after it)
  results/<host>/<date>_<time>_<level>_<what>[_<label>]/   one folder per run (run.json, report.*, raw/)
  results/index.jsonl             one line per run, for `bench runs` and `compare latest`
"""

from __future__ import annotations

import os
import re
from dataclasses import dataclass
from pathlib import Path

from benchsuite.parameters.report import LABEL_MAX_CHARS

TEMP_DIR_NAME = "temp-safe-to-delete"
# Every folder this program creates outside `.bench` starts with this name (core/footprint.py).
OUTSIDE_PREFIX = f"bench-suite-{TEMP_DIR_NAME}"


def repo_root() -> Path:
    return Path(__file__).resolve().parents[3]


@dataclass(frozen=True)
class BenchPaths:
    root: Path
    temp_folder: Path | None = None  # set when the temporary folder is outside `root`

    @classmethod
    def default(cls) -> BenchPaths:
        override = os.environ.get("BENCH_HOME")
        return cls(Path(override) if override else repo_root() / ".bench")

    @property
    def tools(self) -> Path:
        return self.root / "tools"

    @property
    def downloads(self) -> Path:
        return self.root / "cache" / "downloads"

    @property
    def launcher_temp(self) -> Path:
        """TEMP as bench.ps1 and bench.sh set it, outside a run."""
        return self.root / "cache" / "tmp"

    @property
    def temp(self) -> Path:
        return self.temp_folder or self.root / TEMP_DIR_NAME

    @property
    def work(self) -> Path:
        return self.temp / "work"

    @property
    def staged_tools(self) -> Path:
        return self.temp / "tools"

    @property
    def results(self) -> Path:
        return self.root / "results"

    @property
    def config(self) -> Path:
        return self.root / "config.json"

    @property
    def lock(self) -> Path:
        return self.root / "run.lock"

    @property
    def index(self) -> Path:
        return self.results / "index.jsonl"


_SAFE = re.compile(r"[^A-Za-z0-9._-]+")


def safe_name(text: str, max_len: int = LABEL_MAX_CHARS) -> str:
    """A file-system-safe slug: keeps letters, digits, dot, dash, underscore."""
    slug = _SAFE.sub("-", text.strip()).strip("-.")
    return slug[:max_len] or "unnamed"
