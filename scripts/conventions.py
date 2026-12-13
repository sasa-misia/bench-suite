"""Conventions guard: one ratchet for every convention a machine can check.

Rules (id, why, files):
- SIZE:  a code file over 800 lines (split it: pillar 4, small focused files).
- BOM:   a text file starting with a UTF-8 byte order mark (editors/shells on Windows add one;
         it breaks shebangs, JSON parsers and diffs).
- PARAM: numeric literals in benchmark/core logic. Tunable values live in
         src/benchsuite/parameters/<domain>.py with their source (pillar 3); see `_is_neutral`
         for what is not counted.

The committed baseline (scripts/conventions.baseline.json) holds the count per rule and file.
The check fails when a file has MORE findings (fix them) or FEWER (run `--write` to keep the
gain). `--write` never raises a count; `--init` writes the current counts (first setup, or a
new rule). `--list` prints every current finding.
"""

from __future__ import annotations

import ast
import json
import math
import sys
from collections.abc import Iterator
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
BASELINE = ROOT / "scripts" / "conventions.baseline.json"
CODE_DIRS = ("src", "scripts", "tests", "native")
CODE_EXT = {".py", ".ps1", ".cs", ".sh"}
TEXT_EXT = CODE_EXT | {".md", ".toml", ".json", ".yml", ".yaml", ".cmd"}
PARAM_DIR = ROOT / "src" / "benchsuite"
# Registries hold definitions (display decimals of units), not tunables.
PARAM_EXEMPT = (
    ROOT / "src" / "benchsuite" / "parameters",
    ROOT / "src" / "benchsuite" / "core" / "units.py",
)
MAX_LINES = 800
# Registry metadata, not tunables: position of a domain, time estimates shown in the plan,
# download sizes shown in the confirmation (keyword arguments with these names).
REGISTRY_KEYWORDS = {"order", "est_minutes", "size_mb"}
SKIP_PARTS = {".bench", ".git", "__pycache__", ".venv", "legacy"}


def _files(exts: set[str]) -> Iterator[Path]:
    for path in ROOT.rglob("*"):
        rel_parts = path.relative_to(ROOT).parts
        if path.is_file() and path.suffix in exts and not (set(rel_parts) & SKIP_PARTS):
            yield path


def _is_neutral(value: float, parent: ast.AST | None) -> bool:
    # Neutral values: 0, 1, 2 (identity, halves, pairs) and their negatives.
    if value in (0, 1, 2):
        return True
    # Percent conversions: `x * 100` / `x / 100`.
    if value == 100 and isinstance(parent, ast.BinOp) and isinstance(parent.op, ast.Mult | ast.Div):
        return True
    # Unit conversions are definitions, not tunables: powers of ten (1e3, 1e6, 1e9…),
    # binary sizes (1024, 1<<20 written as 1048576) and time (60, 3600).
    if value > 0:
        log10 = math.log10(value)
        if abs(log10 - round(log10)) < 1e-12:
            return True
    if value >= 1024 and float(value).is_integer() and int(value) & (int(value) - 1) == 0:
        return True
    return value in (60, 3600)


def _in_registry_keyword(node: ast.AST, parents: dict[ast.AST, ast.AST]) -> bool:
    current: ast.AST | None = node
    while current is not None:
        if isinstance(current, ast.keyword):
            return current.arg in REGISTRY_KEYWORDS
        if isinstance(current, ast.stmt):
            return False
        current = parents.get(current)
    return False


def param_findings(path: Path) -> list[str]:
    tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
    parents: dict[ast.AST, ast.AST] = {}
    for node in ast.walk(tree):
        for child in ast.iter_child_nodes(node):
            parents[child] = node
    out = []
    for node in ast.walk(tree):
        if not isinstance(node, ast.Constant) or isinstance(node.value, bool):
            continue
        if not isinstance(node.value, int | float):
            continue
        parent = parents.get(node)
        if isinstance(parent, ast.UnaryOp):
            parent = parents.get(parent)
        if isinstance(parent, ast.Subscript) and parent.slice is node:  # indexes a[3]
            continue
        if isinstance(parent, ast.Slice):
            continue
        if _is_neutral(abs(node.value), parent):
            continue
        if _in_registry_keyword(node, parents):
            continue
        out.append(f"{path.relative_to(ROOT)}:{node.lineno}: literal {node.value!r}")
    return out


def collect() -> dict[str, dict[str, list[str]]]:
    found: dict[str, dict[str, list[str]]] = {"SIZE": {}, "BOM": {}, "PARAM": {}}
    for path in _files(TEXT_EXT):
        rel = path.relative_to(ROOT).as_posix()
        raw = path.read_bytes()
        if raw.startswith(b"\xef\xbb\xbf"):
            found["BOM"][rel] = [f"{rel}: starts with a UTF-8 BOM"]
        lines = raw.count(b"\n")
        if path.suffix in CODE_EXT and lines > MAX_LINES:
            found["SIZE"][rel] = [f"{rel}: {lines} lines > {MAX_LINES}"]
        if (
            path.suffix == ".py"
            and path.is_relative_to(PARAM_DIR)
            and not any(path.is_relative_to(e) for e in PARAM_EXEMPT)
        ):
            items = param_findings(path)
            if items:
                found["PARAM"][rel] = items
    return found


def counts(found: dict[str, dict[str, list[str]]]) -> dict[str, dict[str, int]]:
    return {rule: {f: len(v) for f, v in sorted(files.items())} for rule, files in found.items()}


def main(argv: list[str]) -> int:  # noqa: PLR0912 - one branch per CLI mode and outcome
    found = collect()
    current = counts(found)
    if "--list" in argv:
        for rule, files in found.items():
            for items in files.values():
                for item in items:
                    print(f"{rule} {item}")
        return 0
    if "--init" in argv:
        BASELINE.write_text(json.dumps(current, indent=2) + "\n", encoding="utf-8")
        print(f"baseline written: {BASELINE.relative_to(ROOT)}")
        return 0
    baseline: dict[str, dict[str, int]] = (
        json.loads(BASELINE.read_text(encoding="utf-8")) if BASELINE.is_file() else {}
    )
    worse, better = [], []
    for rule, files in current.items():
        allowed = baseline.get(rule, {})
        for file, n in files.items():
            if n > allowed.get(file, 0):
                worse.append(f"{rule} {file}: {n} > baseline {allowed.get(file, 0)}")
                worse += [f"    {i}" for i in found[rule][file]][: n - allowed.get(file, 0) + 5]
        for file, n in allowed.items():
            if files.get(file, 0) < n:
                better.append(f"{rule} {file}: {files.get(file, 0)} < baseline {n}")
    if "--write" in argv:
        tightened = {
            rule: {
                f: min(n, baseline.get(rule, {}).get(f, n))
                for f, n in files.items()
                if f in baseline.get(rule, {})
            }
            for rule, files in current.items()
        }
        BASELINE.write_text(json.dumps(tightened, indent=2) + "\n", encoding="utf-8")
        print("baseline tightened")
        return 0
    for line in worse:
        print(line)
    if better:
        print("Findings went down — keep the gain with: python scripts/conventions.py --write")
        for line in better:
            print(f"  {line}")
    if worse:
        print("New convention findings: move tunable values to src/benchsuite/parameters/.")
    return 1 if worse or better else 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
