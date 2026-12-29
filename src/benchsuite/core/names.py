"""The same device is written in different ways by different programs: finding it by name."""

from __future__ import annotations

import re
from collections.abc import Sequence

_MARKS = re.compile(r"\((?:r|tm|c)\)|[®™©]", re.IGNORECASE)
_NOT_WORD = re.compile(r"[^a-z0-9]+")


def words(name: str) -> str:
    """Lower-case words only: no trademark signs, no punctuation."""
    return " ".join(_NOT_WORD.sub(" ", _MARKS.sub(" ", name).lower()).split())


def find(name: str, names: Sequence[str]) -> int | None:
    """Same name first; then one that only adds words before or after ("… (RADV PHOENIX)").
    "RTX 4070" must not take "RTX 4070 Ti" while the exact one is listed."""
    want, have = words(name), [words(n) for n in names]
    if want in have:
        return have.index(want)
    near = [
        i
        for i, n in enumerate(have)
        if n and want and (f" {want} " in f" {n} " or f" {n} " in f" {want} ")
    ]
    return near[0] if len(near) == 1 else None  # several: a guess would be invented


def same(a: str, b: str) -> bool:
    """Equal words: "RTX 4070" and "RTX 4070 Ti" are two devices."""
    return words(a) == words(b)


def within(a: str, b: str) -> bool:
    """One name holds all the words of the other, in a row."""
    return find(a, [b]) is not None
