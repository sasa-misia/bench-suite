"""Digital signatures of program files (Windows Authenticode), read-only."""

from __future__ import annotations

import sys
from collections.abc import Iterable
from dataclasses import dataclass
from pathlib import Path

from benchsuite.core import proc
from benchsuite.core.paths import repo_root
from benchsuite.parameters.core import SIGNATURES_TIMEOUT_S

VALID = "Valid"
NOT_SIGNED = "NotSigned"
# The file was changed after it was signed, or its certificate is not trusted.
ALTERED = "HashMismatch"
NOT_TRUSTED = "NotTrusted"


@dataclass(frozen=True)
class Signature:
    path: str
    exists: bool | None  # None = this user may not look: not the same as missing
    status: str | None  # Authenticode status; None = not readable
    signer: str | None


def read(
    paths: Iterable[str], work_dir: Path, raw_dir: Path
) -> tuple[dict[str, Signature], list[str]]:
    """{lower-case path: signature} and the errors. Empty on systems without Authenticode. The
    list goes through a file, never on a command line."""
    unique = sorted({p for p in paths if p})
    if sys.platform != "win32" or not unique:
        return {}, []
    list_file = work_dir / "signatures.txt"
    list_file.write_text("\n".join(unique), encoding="utf-8")
    data = proc.powershell_json(
        repo_root() / "native" / "windows" / "signatures.ps1",
        ["-ListFile", str(list_file)],
        timeout_s=SIGNATURES_TIMEOUT_S,
        log_to=raw_dir / "signatures.log",
    )
    found = {
        f["path"].lower(): Signature(f["path"], f["exists"], f["status"], f["signer"])
        for f in proc.as_list(data.get("files"))
    }
    return found, [str(e) for e in proc.as_list(data.get("collection_errors"))]
