"""Running external programs: timeouts, captured output saved as raw evidence, errors with context."""

from __future__ import annotations

import json
import logging
import os
import subprocess
import time
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from benchsuite.core import scheduling
from benchsuite.parameters.core import PROCESS_TIMEOUT_S

log = logging.getLogger("bench.proc")


class ProcessError(RuntimeError):
    pass


@dataclass(frozen=True)
class ProcResult:
    args: tuple[str, ...]
    returncode: int
    stdout: str
    stderr: str
    elapsed_s: float


def run(
    args: Sequence[str | Path],
    *,
    timeout_s: float = PROCESS_TIMEOUT_S,
    cwd: Path | None = None,
    env: Mapping[str, str] | None = None,
    log_to: Path | None = None,
    check: bool = True,
    priority: scheduling.Priority = scheduling.Priority.NORMAL,
) -> ProcResult:
    """Run a program (never through a shell). With `log_to`, stdout and stderr are saved there.
    `priority`: what `scheduling.needed` says of the test."""
    argv = tuple(str(a) for a in args)
    log.info("run: %s", " ".join(argv))
    start = time.perf_counter()
    try:
        with subprocess.Popen(
            argv,
            # Never this process's input: it is the app's pipe (cli_output.py), and on Windows
            # Python and git hang at their start while somebody else is reading it.
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            encoding="utf-8",
            errors="replace",
            cwd=cwd,
            env=dict(env) if env is not None else None,
            creationflags=scheduling.creation_flags(priority),
        ) as program:
            try:
                scheduling.adopt(program.pid, Path(argv[0]).name, priority)
                stdout, stderr = program.communicate(timeout=timeout_s)
            except BaseException:  # also a stop asked by the user: nothing is left running
                program.kill()
                raise
    except subprocess.TimeoutExpired as exc:
        raise ProcessError(f"timeout after {timeout_s:.0f}s: {' '.join(argv)}") from exc
    except OSError as exc:
        raise ProcessError(f"cannot start {argv[0]}: {exc}") from exc
    elapsed = time.perf_counter() - start
    log.info("exit %d after %.2fs: %s", program.returncode, elapsed, Path(argv[0]).name)
    result = ProcResult(argv, program.returncode, stdout or "", stderr or "", elapsed)
    if log_to is not None:
        log_to.parent.mkdir(parents=True, exist_ok=True)
        log_to.write_text(
            f"$ {' '.join(argv)}\n# exit {result.returncode}, {elapsed:.2f}s\n"
            f"--- stdout ---\n{result.stdout}\n--- stderr ---\n{result.stderr}\n",
            encoding="utf-8",
        )
    if check and result.returncode != 0:
        tail = (result.stderr or result.stdout).strip()[-800:]
        raise ProcessError(f"{Path(argv[0]).name} exited with {result.returncode}: {tail}")
    return result


def windows_powershell_env() -> dict[str, str]:
    """The environment without PSModulePath: started from PowerShell 7, Windows PowerShell would
    inherit its module folders and fail to load its own modules."""
    return {k: v for k, v in os.environ.items() if k.upper() != "PSMODULEPATH"}


def powershell_json(
    script: Path,
    script_args: Sequence[str] = (),
    *,
    timeout_s: float = PROCESS_TIMEOUT_S,
    log_to: Path | None = None,
) -> Any:
    """Run a Windows PowerShell script whose whole stdout is one JSON document."""
    result = run(
        [
            "powershell.exe",
            "-NoProfile",
            "-NonInteractive",
            "-ExecutionPolicy",
            "Bypass",
            "-File",
            script,
            *script_args,
        ],
        timeout_s=timeout_s,
        log_to=log_to,
        env=windows_powershell_env(),
    )
    text = result.stdout.strip()
    try:
        return json.loads(text)
    except json.JSONDecodeError as exc:
        raise ProcessError(
            f"{script.name} did not print valid JSON: {exc}; got {text[:300]!r}"
        ) from exc


def as_list(value: Any) -> list[Any]:
    """A JSON array produced by PowerShell. ConvertTo-Json writes a one-element array as the
    bare element and an empty one as null whenever an expression unrolls it, so every reader of
    PowerShell output normalises its arrays here."""
    if value is None:
        return []
    return value if isinstance(value, list) else [value]
