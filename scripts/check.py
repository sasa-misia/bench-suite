"""The project's check command (`bench.ps1 check` / `./bench.sh check`).

Runs, in order, and fails on the first failing step: formatter check, linter, type checker,
tests (without the `hardware` marker), conventions guard. `--fix` formats and auto-fixes first.
"""

from __future__ import annotations

import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PY = sys.executable
# The tests' files stay in the project too (same folder as a run's temporary files).
TEST_TEMP = ROOT / ".bench" / "temp-safe-to-delete" / "pytest"


def step(name: str, args: list[str]) -> bool:
    print(f"== {name}: {' '.join(args[2:]) if args[0] == PY else ' '.join(args)}", flush=True)
    return subprocess.run(args, cwd=ROOT, check=False).returncode == 0


def main(argv: list[str]) -> int:
    if {"-h", "--help"} & set(argv):
        print(__doc__)
        return 0
    if unknown := set(argv) - {"--fix"}:
        print(f"unknown option: {' '.join(sorted(unknown))} (only --fix and --help)")
        return 2
    fix = "--fix" in argv
    targets = ["src", "tests", "scripts"]
    if fix:
        step("format", [PY, "-m", "ruff", "format", *targets])
        step("lint --fix", [PY, "-m", "ruff", "check", "--fix", *targets])
    steps = [
        ("format", [PY, "-m", "ruff", "format", "--check", *targets]),
        ("lint", [PY, "-m", "ruff", "check", *targets]),
        # Every platform is type-checked from any platform: Linux/macOS breakage shows up locally.
        *(
            (
                f"types ({platform})",
                [
                    PY,
                    "-m",
                    "mypy",
                    "--platform",
                    platform,
                    "--cache-dir",
                    f".mypy_cache/{platform}",
                ],
            )
            for platform in ("win32", "linux", "darwin")
        ),
        (
            "tests",
            [
                PY,
                "-m",
                "pytest",
                "-m",
                "not hardware",
                "--basetemp",
                str(TEST_TEMP),
            ],
        ),
        ("conventions", [PY, "scripts/conventions.py"]),
        ("agents", [PY, "scripts/agents.py", "check"]),
    ]
    TEST_TEMP.parent.mkdir(parents=True, exist_ok=True)
    try:
        for name, args in steps:
            if not step(name, args):
                print(f"FAILED: {name}")
                return 1
    finally:
        shutil.rmtree(TEST_TEMP, ignore_errors=True)
        if not any(TEST_TEMP.parent.iterdir()):
            TEST_TEMP.parent.rmdir()
    print("OK: all checks passed")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
