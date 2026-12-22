"""The Unix launcher must be runnable right after a clone made from a Windows checkout."""

from __future__ import annotations

import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from benchsuite.core.proc import windows_powershell_env

ROOT = Path(__file__).resolve().parents[1]


def test_bench_sh_has_unix_line_endings() -> None:
    assert b"\r" not in (ROOT / "bench.sh").read_bytes()


@pytest.mark.skipif(
    not (ROOT / ".bench" / "tools" / "uv").is_dir(), reason="needs uv, which the launcher installs"
)
def test_the_launcher_leaves_nothing_in_the_users_temporary_folder(tmp_path: Path) -> None:
    """uv keeps lock files in TEMP: they must land in `.bench`, like everything else."""
    windows = ("powershell.exe", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", "bench.ps1")
    command = windows if sys.platform == "win32" else ("sh", "bench.sh")
    env = {k: v for k, v in windows_powershell_env().items() if k != "BENCH_USER_TEMP"}
    env |= dict.fromkeys(("TEMP", "TMP", "TMPDIR"), str(tmp_path))
    done = subprocess.run(
        [*command, "--version"], cwd=ROOT, env=env, capture_output=True, text=True, check=False
    )
    assert done.returncode == 0, done.stderr
    assert not list(tmp_path.iterdir())


@pytest.mark.skipif(
    sys.platform != "win32" or not (ROOT / ".bench" / "tools" / "uv").is_dir(),
    reason="needs Windows and uv, which the launcher installs",
)
@pytest.mark.parametrize("shell", ["powershell.exe", "pwsh.exe"])  # 5.1 and 7 differ on $null
def test_the_launcher_does_not_change_the_users_powershell_window(shell: str) -> None:
    """A script run from an open window shares its environment: TEMP or UV_CACHE_DIR left behind
    would send the files of other programs into `.bench`."""
    if shutil.which(shell) is None:
        pytest.skip(f"{shell} is not installed")
    show = "(Get-ChildItem env: | ForEach-Object { $_.Name + '=' + $_.Value }) -join '|'"
    script = f"$before = {show}; $null = .\\bench.ps1 --version; $code = $LASTEXITCODE; "
    script += f"$after = {show}; if ($before -ne $after) {{ $after; exit 9 }}; exit $code"
    env = {k: v for k, v in windows_powershell_env().items() if k != "BENCH_USER_TEMP"}
    done = subprocess.run(
        [shell, "-NoProfile", "-ExecutionPolicy", "Bypass", "-Command", script],
        cwd=ROOT,
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )
    assert done.returncode == 0, done.stdout + done.stderr


@pytest.mark.skipif(
    shutil.which("git") is None or not (ROOT / ".git").exists(), reason="needs a git checkout"
)
def test_bench_sh_is_executable_in_git() -> None:
    """Windows has no executable bit, so git must store it (git update-index --chmod=+x)."""
    entry = subprocess.run(
        ["git", "ls-files", "-s", "bench.sh"], cwd=ROOT, capture_output=True, text=True, check=True
    ).stdout
    assert entry.startswith("100755"), entry
