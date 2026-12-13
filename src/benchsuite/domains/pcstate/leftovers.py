"""Heuristic for "possible leftovers" of uninstalled programs: folders in AppData, LocalAppData,
ProgramData and Program Files whose name matches no installed program. Pure functions.

Matching rule (documented in the report): names are compared lowercase with only letters and
digits kept. A folder matches a program when its name equals, contains or is contained in a
token of that program — the display name, the publisher, their first word, and every folder
of the install location — with substring matches only for strings of at least
LEFTOVER_MIN_TOKEN_LEN characters. A folder that holds a running program, a startup entry or
a service is in use, never a leftover. Folders in LEFTOVER_EXCLUDED belong to Windows or to
shared trees. The result is a list of candidates to check by hand, never a certainty.
"""

from __future__ import annotations

import re
from collections.abc import Iterable, Sequence

from benchsuite.core.i18n import T
from benchsuite.domains.pcstate.common import is_under, norm, path_rules
from benchsuite.domains.pcstate.installed import InstalledProgram
from benchsuite.parameters.pcstate import LEFTOVER_EXCLUDED, LEFTOVER_MIN_TOKEN_LEN

_NON_ALNUM = re.compile(r"[^a-z0-9]+")

RULE = T("pcstate.disk_usage.leftover_rule", min_len=LEFTOVER_MIN_TOKEN_LEN)


def normalize(text: str) -> str:
    return _NON_ALNUM.sub("", text.lower())


def _first_word(text: str) -> str:
    words = re.split(r"[\s\-_.,()]+", text.strip())
    return normalize(words[0]) if words and words[0] else ""


def program_tokens(
    programs: Iterable[InstalledProgram], extra_names: Iterable[str] = ()
) -> frozenset[str]:
    """Tokens of the installed programs; `extra_names`: Store package and display names."""
    tokens: set[str] = set()
    for name in extra_names:
        tokens.add(normalize(name))
        tokens.add(_first_word(name))
    for p in programs:
        for text in (p.name, p.publisher or ""):
            tokens.add(normalize(text))
            tokens.add(_first_word(text))
        for path in (p.location, path_rules(p.icon).dirname(p.icon) if p.icon else None):
            if path:
                parts = path.replace("/", "\\").split("\\")[1:]  # skip the drive
                tokens.update(normalize(part) for part in parts)
    tokens.discard("")
    return frozenset(tokens)


def matches(folder_name: str, tokens: frozenset[str]) -> bool:
    f = normalize(folder_name)
    if not f or f in tokens:
        return True  # a name without letters/digits cannot be judged: never flagged
    if len(f) >= LEFTOVER_MIN_TOKEN_LEN and any(f in t for t in tokens):
        return True
    return any(len(t) >= LEFTOVER_MIN_TOKEN_LEN and t in f for t in tokens)


def candidates(
    folders: Sequence[str], tokens: frozenset[str], in_use_paths: Iterable[str]
) -> list[str]:
    """Folders (full paths) that are possible leftovers."""
    in_use = [norm(p) for p in in_use_paths if p]
    out = []
    for folder in folders:
        name = path_rules(folder).basename(folder.rstrip("\\/"))
        if name.lower() in LEFTOVER_EXCLUDED or matches(name, tokens):
            continue
        if any(is_under(p, [folder]) for p in in_use):
            continue
        out.append(folder)
    return out
