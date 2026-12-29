"""Run one program with administrator rights, asking the user with the Windows prompt (UAC).

For benchmarks that need an administrator only for one step (`Benchmark.asks_admin`): the suite
keeps running without rights; just before the prompt the terminal says which test asks, which
program will run and what it does, then the user answers Yes or No. Nothing else is elevated.
When the suite already runs as administrator the program runs directly, the same way, with no
prompt. An elevated process's output cannot be read by its caller, so programs that report write
to the file their `--out`-like option names, and their error to `<out>.err`.
"""

from __future__ import annotations

import json
import subprocess
from collections.abc import Callable, Sequence
from pathlib import Path
from typing import Any

from benchsuite.core import proc, scheduling, signatures
from benchsuite.core.i18n import T, UserText
from benchsuite.core.model import BenchSkipped
from benchsuite.parameters.core import ELEVATION_ANSWER_S, ERROR_CANCELLED

# The "runas" verb shows the prompt; the program and its arguments come in through the
# environment, never inside the script text. Start returns once the user said Yes: the script then
# creates the BENCH_ELEVATE_MARK file, so a timeout can tell "no answer" from "the program ran too
# long". Prints one JSON line: done (with the exit code) or error (with the Windows error code).
# Not Start-Process: its exception keeps the message, in the system's language, without the code.
SCRIPT = """
$ErrorActionPreference = 'Stop'
$a = ConvertFrom-Json $env:BENCH_ELEVATE_ARGS  # not piped: 5.1 would keep the array whole
$q = ($a | ForEach-Object { '"' + $_ + '"' }) -join ' '
try {
  $i = New-Object Diagnostics.ProcessStartInfo $env:BENCH_ELEVATE_EXE, $q
  $i.Verb = 'runas'; $i.UseShellExecute = $true; $i.WindowStyle = 'Hidden'
  $p = [Diagnostics.Process]::Start($i)
  [IO.File]::WriteAllText($env:BENCH_ELEVATE_MARK, 'started')
  $p.WaitForExit()
  @{ status = 'done'; exit = $p.ExitCode } | ConvertTo-Json -Compress
} catch {
  $x = $_.Exception
  while ($x.InnerException) { $x = $x.InnerException }  # PowerShell wraps the Windows error
  @{ status = 'error'; code = $x.NativeErrorCode; error = $x.Message } | ConvertTo-Json -Compress
}
"""

Say = Callable[[UserText], None]


class ElevatedTimeoutError(proc.ProcessError):
    """The program run as administrator went past its time; what it started may still go on."""


def run_as_admin(
    exe: Path,
    args: Sequence[str],
    *,
    is_admin: bool,
    purpose: UserText,
    say: Say,
    timeout_s: float,
    log_to: Path,
) -> int:
    """Run `exe args` as administrator and return its exit code. Without rights, Windows asks
    the user first; BenchSkipped when they say No or do not answer within ELEVATION_ANSWER_S."""
    argv = [str(a) for a in args]
    if is_admin:
        try:
            done = proc.run([exe, *argv], timeout_s=timeout_s, log_to=log_to, check=False)
        except proc.ProcessError as exc:
            if isinstance(exc.__cause__, subprocess.TimeoutExpired):
                raise ElevatedTimeoutError(str(exc)) from exc
            raise
        return done.returncode
    if any('"' in a or a.endswith("\\") for a in argv):
        # Each argument is passed in double quotes: a quote inside, or a final backslash (\"
        # reads as a literal quote), would split or merge arguments.
        raise ValueError('arguments of an elevated program cannot contain " or end with \\')
    say(
        T(
            "runner.admin_prompt_now",
            program=exe.name,
            purpose=purpose,
            publisher=_publisher(exe, log_to.parent),
        )
    )
    mark = log_to.with_name(log_to.name + ".started")
    mark.unlink(missing_ok=True)
    env = {
        **proc.windows_powershell_env(),
        "BENCH_ELEVATE_EXE": str(exe),
        "BENCH_ELEVATE_ARGS": json.dumps(argv),
        "BENCH_ELEVATE_MARK": str(mark),
    }
    try:
        result = proc.run(
            ["powershell.exe", "-NoProfile", "-NonInteractive", "-Command", SCRIPT],
            timeout_s=timeout_s + ELEVATION_ANSWER_S,
            env=env,
            log_to=log_to,
        )
    except proc.ProcessError as exc:
        if not isinstance(exc.__cause__, subprocess.TimeoutExpired):
            raise
        if mark.is_file():
            # Yes was answered and the program ran past its time. Without rights it cannot be
            # stopped from here: say so with its name.
            raise ElevatedTimeoutError(
                f"{exe.name}, started as administrator, ran past {timeout_s:.0f} s"
                " and may still be running"
            ) from exc
        raise BenchSkipped(T("runner.admin_no_answer", error=str(exc))) from exc
    finally:
        mark.unlink(missing_ok=True)
    scheduling.out_of_reach(exe.name)
    status = _status(result.stdout)
    if status.get("code") == ERROR_CANCELLED:
        raise BenchSkipped(T("runner.admin_declined"))
    if status["status"] != "done":
        raise proc.ProcessError(f"cannot start {exe.name} as administrator: {status.get('error')}")
    code: int = status["exit"]
    return code


def run_json_as_admin(
    exe: Path,
    args: Sequence[str],
    *,
    out: Path,
    out_flag: str = "--out",
    is_admin: bool,
    purpose: UserText,
    say: Say,
    timeout_s: float,
    log_to: Path,
) -> Any:
    """`exe args <out_flag> <out>` as administrator (see run_as_admin); the JSON it wrote to
    `out`. ProcessError with the program's own error (`<out>.err`) when it fails."""
    out.parent.mkdir(parents=True, exist_ok=True)
    for stale in (out, err_file(out)):
        stale.unlink(missing_ok=True)
    code = run_as_admin(
        exe,
        [*args, out_flag, str(out)],
        is_admin=is_admin,
        purpose=purpose,
        say=say,
        timeout_s=timeout_s,
        log_to=log_to,
    )
    if code != 0:
        reason = err_file(out).read_text("utf-8").strip() if err_file(out).is_file() else ""
        raise proc.ProcessError(f"{exe.name} exit {code}: {reason or 'no error file'}")
    try:
        return json.loads(out.read_text("utf-8-sig"))
    except (OSError, json.JSONDecodeError) as exc:
        raise proc.ProcessError(f"{exe.name} wrote no valid JSON to {out}: {exc}") from exc


def _publisher(exe: Path, folder: Path) -> UserText:
    """What the prompt will show as publisher, read from the program's own signature: a probe
    compiled on this PC is unsigned, PowerShell is Microsoft's, a downloaded tool is its own."""
    try:
        found, errors = signatures.read([str(exe)], folder, folder)
    except (proc.ProcessError, OSError) as exc:
        return T("runner.admin_publisher_unread", error=str(exc))
    sig = found.get(str(exe).lower())
    if sig is None or sig.status is None:
        return T("runner.admin_publisher_unread", error="; ".join(errors) or "no result")
    if sig.status == signatures.VALID and sig.signer:
        return T("runner.admin_publisher", signer=sig.signer)
    return T("runner.admin_unsigned", program=exe.name)


def err_file(out: Path) -> Path:
    return out.with_name(out.name + ".err")


def _status(stdout: str) -> dict[str, Any]:
    try:
        status: dict[str, Any] = json.loads(stdout.strip())
    except json.JSONDecodeError as exc:
        raise proc.ProcessError(f"the elevation script printed {stdout[:300]!r}") from exc
    return status
