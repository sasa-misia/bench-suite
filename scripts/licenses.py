"""Licences of the crates inside the desktop app: each one must be allowed, and their texts go with
the exe (`THIRD_PARTY_LICENSES.txt`). Called by `scripts/build_app.py`, which has the pinned cargo.

Adapted from `scripts/licenses.py` of vst3-list and wav2flac (same author, MIT).
"""

from __future__ import annotations

import json
import re
import subprocess
from collections.abc import Mapping
from pathlib import Path
from typing import Any

from benchsuite.core.paths import repo_root

APP = repo_root() / "native" / "app"
COLLECTED = APP / "licenses"
NATIVE = COLLECTED / "native"  # C code the Rust toolchain links into the exe

# Licences that let us publish the programs under MIT, as long as their texts go with them. Add one only after reading it.
ALLOWED = {
    "Apache-2.0",
    "BSD-2-Clause",
    "BSD-3-Clause",
    "BSL-1.0",
    "ISC",
    # Slint: free for desktop apps that show its AboutSlint widget (native/app/ui/app.slint).
    "LicenseRef-Slint-Royalty-free-2.0",
    "MIT",
    "Unicode-3.0",
    "Zlib",
}
NOT_CHOSEN = re.compile(r"GPL|Slint-Software", re.IGNORECASE)  # Slint's other two licences

LICENSE_NAME = re.compile(r"licen[sc]e|copying", re.IGNORECASE)
NOTICE_NAME = re.compile(
    r"copyright|notice", re.IGNORECASE
)  # published too, but not a licence by itself
NOT_TEXTS = {".rs", ".a"}  # code and libraries with such a name
# A model still to be filled in is not the notice of anybody.
TEMPLATE = re.compile(r"<year>|<copyright holders?>|\[year\] \[fullname\]", re.IGNORECASE)


def words(expression: str) -> list[str]:
    """Pieces of an SPDX expression; the old "MIT/Apache-2.0" means OR.

    >>> words("(MIT/ISC) AND Zlib")
    ['(', 'MIT', 'OR', 'ISC', ')', 'AND', 'Zlib']
    """
    return re.findall(r"[()]|[^\s()]+", expression.replace("/", " OR "))


def is_allowed(expression: str) -> bool:
    """Whether the allowed licences are enough to satisfy an SPDX expression.

    >>> [is_allowed(e) for e in ("MIT", "GPL-3.0-only", "MIT OR GPL-3.0-only", "MIT AND GPL-3.0-only")]
    [True, False, True, False]
    >>> is_allowed("(MIT OR Apache-2.0) AND Zlib"), is_allowed("GPL-3.0-only/MIT"), is_allowed("(MIT OR ISC) AND X")
    (True, True, False)
    >>> is_allowed("MIT OR GPL-3.0-only AND X"), is_allowed("Apache-2.0 WITH LLVM-exception")
    (True, False)
    >>> is_allowed("MIT OR")
    Traceback (most recent call last):
    ValueError: not an SPDX expression: MIT OR
    """
    rest = words(expression)

    def one() -> bool:
        word = rest.pop(0) if rest else ")"
        if word == "(":
            result = any_of()
            if not rest or rest.pop(0) != ")":
                raise ValueError(f"not an SPDX expression: {expression}")
            return result
        if word in {")", "AND", "OR", "WITH"}:
            raise ValueError(f"not an SPDX expression: {expression}")
        if rest[:1] == ["WITH"]:  # an exception changes the licence: it needs its own entry
            word = " ".join([word, *rest[:2]])
            del rest[:2]
        return word in ALLOWED

    def all_of() -> bool:
        results = [one()]
        while rest[:1] == ["AND"]:
            rest.pop(0)
            results.append(one())
        return all(results)

    def any_of() -> bool:
        results = [all_of()]
        while rest[:1] == ["OR"]:
            rest.pop(0)
            results.append(all_of())
        return any(results)

    result = any_of()
    if rest:
        raise ValueError(f"not an SPDX expression: {expression}")
    return result


def is_from(repository: str, project: str) -> bool:
    """Whether the repository of a crate is the one of a file in licenses/.

    >>> [is_from(r, "https://x.org/egui") for r in ("https://x.org/egui.git", "https://x.org/egui/tree/a", "https://x.org/egui2")]
    [True, True, False]
    """
    return re.fullmatch(re.escape(project) + r"(\.git)?(/.*)?", repository) is not None


def read_metadata(cargo: str, env: Mapping[str, str], target: str) -> dict[str, Any]:
    command = [cargo, "metadata", "--locked", "--format-version", "1", "--filter-platform", target]
    done = subprocess.run(command, cwd=APP, env=env, check=True, stdout=subprocess.PIPE)
    metadata: dict[str, Any] = json.loads(done.stdout)
    return metadata


def shipped(
    metadata: dict[str, Any], cargo: str, env: Mapping[str, str], target: str
) -> list[dict[str, Any]]:
    """The crates that end up in the exe: not ours, nor those used only to build or to test. Asked
    to `cargo tree`: the metadata also has optional crates that no chosen feature turns on."""
    command = [cargo, "tree", "--locked", "--target", target, "--edges", "normal,no-proc-macro"]
    command += ["--prefix", "none", "--format", "{p}"]
    tree = subprocess.run(
        command, cwd=APP, env=env, check=True, stdout=subprocess.PIPE, text=True, encoding="utf-8"
    )
    names = {tuple(line.split()[:2]) for line in tree.stdout.splitlines() if line.strip()}
    root = metadata["resolve"]["root"]
    crates = [
        p
        for p in metadata["packages"]
        if p["id"] != root and (p["name"], f"v{p['version']}") in names
    ]
    if len(crates) != len(names) - 1:
        raise ValueError(f"cargo tree lists {len(names) - 1} crates, found {len(crates)}")
    return sorted(crates, key=lambda p: (p["name"], p["version"]))


def is_own_license(file: Path, folder: Path) -> bool:
    """Whether a file holds the licence of the crate itself, not a bare notice or the licence of a part of it.

    >>> crate = Path("crate")
    >>> [is_own_license(crate / f, crate) for f in ("LICENSE-MIT", "UNLICENSE", "COPYING", "LICENSES/MIT.txt")]
    [True, True, True, True]
    >>> [is_own_license(crate / f, crate) for f in ("COPYRIGHT", "NOTICE", "fonts/LICENSE.txt")]
    [False, False, False]
    """
    return file.parent == folder / "LICENSES" or (
        file.parent == folder and bool(LICENSE_NAME.search(file.name))
    )


def is_collected(file: Path, folder: Path) -> bool:
    if file.suffix in NOT_TEXTS or NOT_CHOSEN.search(file.name) or not file.is_file():
        return False
    # fonts keep their licence in a text file next to them, sometimes with the name of the font
    beside_font = file.suffix == ".txt" and any(file.parent.glob("*.[to]tf"))
    named = bool(LICENSE_NAME.search(file.name) or NOTICE_NAME.search(file.name))
    return beside_font or "LICENSES" in file.relative_to(folder).parts[:-1] or named


def texts_of(crate: dict[str, Any], collected: dict[Path, str]) -> tuple[list[str], set[Path]]:
    """The licence texts of a crate, and the files of licenses/ used for it. No text for the crate itself is an error."""
    folder = Path(crate["manifest_path"]).parent
    texts, complete = [], False
    for file in sorted(folder.rglob("*")):
        if is_collected(file, folder):
            text = file.read_text(encoding="utf-8-sig").strip()
            if text and not TEMPLATE.search(text):
                texts.append(text)
                complete = complete or is_own_license(file, folder)
    used = {f for f, project in collected.items() if is_from(crate["repository"] or "", project)}
    texts += [file.read_text(encoding="utf-8").strip() for file in sorted(used)]
    if crate["license"] == "Apache-2.0" and not any("Apache License" in t for t in texts):
        raise ValueError(f"{crate['name']} {crate['version']} has no text of its only licence")
    if not complete and not used:
        raise ValueError(
            f"{crate['name']} {crate['version']} has no licence text: add it to native/app/licenses/ from {crate['repository']}"
        )
    return texts, used


def collected_texts(folder: Path = COLLECTED) -> dict[Path, str]:
    """Texts that the crates forgot to include, each with the project it belongs to in its first line."""
    result = {}
    for file in sorted(folder.glob("*.txt")):
        first = file.read_text(encoding="utf-8").split("\n", 1)[0]
        if not first.startswith("Project: "):
            raise ValueError(
                f"{file}: the first line must be 'Project: <address of the repository>'"
            )
        result[file] = first[len("Project: ") :]
    return result


def document(crates: list[dict[str, Any]], texts: dict[str, list[str]]) -> str:
    """The file to publish. Equal texts, whatever their line breaks, appear once."""
    numbers: dict[str, int] = {}
    bodies: list[str] = []
    rows = []
    for crate in crates:
        label = f"{crate['name']} {crate['version']}"
        mine = []
        for text in texts[crate["id"]]:
            key = " ".join(text.split())
            if key not in numbers:
                bodies.append(text)
                numbers[key] = len(bodies)
            mine.append(numbers[key])
        address = f"https://crates.io/crates/{crate['name']}/{crate['version']}"
        shown = ", ".join(str(n) for n in sorted(set(mine)))
        rows.append(
            f"{label}\n    licence: {crate['license']}\n    source: {address}\n    texts: {shown}"
        )
    line = "=" * 80
    parts = [
        "Third-party code inside bench-suite.exe, with its licences.\n"
        "Slint is used under its royalty-free licence.\n"
        "The Rust standard library has its own file: RUST_STANDARD_LIBRARY_LICENSES.html.\n"
        "Written by scripts/licenses.py."
    ]
    parts.append("PARTS\n\n" + "\n".join(rows))
    for file, project in collected_texts(NATIVE).items():
        parts.append(f"C LIBRARY {project}\n\n{file.read_text(encoding='utf-8').strip()}")
    parts += [f"TEXT {number}\n\n{body}" for number, body in enumerate(bodies, 1)]
    return f"\n\n{line}\n".join(parts) + "\n"


def third_party(cargo: str, env: Mapping[str, str], target: str) -> str:
    """The text to publish with the exe; an error that lists every licence problem."""
    metadata = read_metadata(cargo, env, target)
    problems = []
    # also what only builds or tests: nothing with an unknown licence comes in unnoticed
    for crate in metadata["packages"]:
        try:
            if not is_allowed(crate["license"] or ""):
                problems.append(f"{crate['name']}: licence not allowed: {crate['license']}")
        except ValueError as error:
            problems.append(f"{crate['name']}: {error}")
    crates, collected = shipped(metadata, cargo, env, target), collected_texts()
    texts: dict[str, list[str]] = {}
    used: set[Path] = set()
    for crate in crates:
        try:
            texts[crate["id"]], files = texts_of(crate, collected)
            used |= files
        except ValueError as error:
            problems.append(str(error))
    problems += [f"{f.name}: no crate needs it, remove it" for f in sorted(set(collected) - used)]
    if problems:
        raise ValueError("licences of the app:\n  " + "\n  ".join(problems))
    return document(crates, texts)
