"""Localisation: user-facing text lives in catalogs, the code only references keys.

- `T("cpu.sustained.finding.throttling", drop=23.5)` creates a translatable text: a stable key
  plus parameters. It is stored as is in run.json (`{"key": ..., "params": ...}`) and rendered
  in the chosen language only when shown, so any past run renders in any supported language.
- A plain `str` is data, shown verbatim (an app name, a path, a tool's error message).
- Catalogs: `src/benchsuite/locales/<lang>/*.json`, nested objects flattened to dotted keys.
  Every language, English included, has the same keys and placeholders (`tests/test_i18n.py`).
  Adding a language = adding a folder and its code to SUPPORTED.
- Language: `--lang`, else `BENCH_LANG`, else `bench config lang` (saved in `.bench/config.json`),
  else the operating system's UI language when supported, else English. "auto" = the system's.
"""

from __future__ import annotations

import ctypes
import json
import locale
import os
import string
import sys
from collections.abc import Mapping
from dataclasses import dataclass, field
from functools import cache
from pathlib import Path
from typing import Any

from benchsuite.core import config

SUPPORTED = ("en", "it")
FALLBACK = "en"
AUTO = "auto"
LOCALES_DIR = Path(__file__).resolve().parents[1] / "locales"
# Windows LANGID primary language ids (winnt.h LANG_* constants) of the supported languages.
WINDOWS_PRIMARY_LANG = {0x09: "en", 0x10: "it"}
PRIMARY_LANG_MASK = 0x3FF


class CatalogError(ValueError):
    pass


@dataclass(frozen=True)
class Text:
    key: str
    params: Mapping[str, Any] = field(default_factory=dict)

    def __str__(self) -> str:  # for logs and exception messages
        return render(self, FALLBACK)


UserText = str | Text  # str = verbatim data, Text = translatable


@dataclass(frozen=True)
class Lines:
    """A parameter rendered one item per line (lists are joined with ", ")."""

    items: tuple[Any, ...]


def T(key: str, **params: Any) -> Text:  # noqa: N802 - conventional name of the marker
    return Text(key, params)


# Catalog suffix per operating system: Windows keeps the unsuffixed keys older runs refer to.
OS_KEY_SUFFIX = {"windows": "", "linux": "_linux", "darwin": "_darwin"}


def platform_key(key: str, os_name: str) -> str:
    """The catalog key for this OS; an unknown system is an error, never a silent fallback."""
    if os_name not in OS_KEY_SUFFIX:
        raise ValueError(f"no platform text for {os_name!r}")
    return f"{key}{OS_KEY_SUFFIX[os_name]}"


def platform_text(key: str, os_name: str) -> Text:
    """A translatable text whose catalog entry varies by operating system (base or _suffix)."""
    return T(platform_key(key, os_name))


def _flatten(prefix: str, node: Any, out: dict[str, str], origin: Path) -> None:
    if isinstance(node, list) and all(isinstance(line, str) for line in node):
        node = "\n".join(node)  # a list of lines: the steps of a guide
    if isinstance(node, str):
        if prefix in out:
            raise CatalogError(f"{origin}: key {prefix!r} defined twice")
        out[prefix] = node
        return
    if not isinstance(node, dict):
        raise CatalogError(f"{origin}: {prefix!r} must be a string, a list of strings or an object")
    for name, child in node.items():
        _flatten(f"{prefix}.{name}" if prefix else name, child, out, origin)


@cache
def catalog(lang: str) -> dict[str, str]:
    folder = LOCALES_DIR / lang
    if not folder.is_dir():
        raise CatalogError(f"no catalog folder for language {lang!r}: {folder}")
    merged: dict[str, str] = {}
    for file in sorted(folder.glob("*.json")):
        _flatten("", json.loads(file.read_text(encoding="utf-8")), merged, file)
    return merged


def placeholders(template: str) -> set[str]:
    return {
        name.split(".")[0].split("[")[0]
        for _, name, _, _ in string.Formatter().parse(template)
        if name
    }


def _render_param(value: Any, lang: str) -> Any:
    if isinstance(value, Text):
        return render(value, lang)
    if isinstance(value, Lines):
        return "\n".join(f"  - {_render_param(v, lang)}" for v in value.items)
    if isinstance(value, list | tuple):
        return ", ".join(str(_render_param(v, lang)) for v in value)
    return value


def render(text: UserText | None, lang: str | None = None) -> str:
    """The text in `lang` (default: the current language); "" for None. A key missing in `lang`
    falls back to English; a key missing everywhere raises (a bug the i18n test catches)."""
    if text is None:
        return ""
    if isinstance(text, str):
        return text
    lang = lang or current()
    template = catalog(lang).get(text.key) or catalog(FALLBACK).get(text.key)
    if template is None:
        raise CatalogError(f"missing text key {text.key!r}")
    params = {k: _render_param(v, lang) for k, v in text.params.items()}
    try:
        return template.format(**params)
    except (KeyError, IndexError, ValueError) as exc:
        raise CatalogError(f"cannot render {text.key!r} with {params}: {exc}") from exc


def system_language() -> str:
    """The OS user-interface language if supported, else English."""
    if sys.platform == "win32":
        langid = ctypes.windll.kernel32.GetUserDefaultUILanguage()
        return WINDOWS_PRIMARY_LANG.get(langid & PRIMARY_LANG_MASK, FALLBACK)
    for var in ("LC_ALL", "LC_MESSAGES", "LANG"):
        value = os.environ.get(var, "")
        if value and value not in ("C", "POSIX"):
            return supported_or_fallback(value)
    return supported_or_fallback(locale.getlocale()[0] or "")


def supported_or_fallback(code: str) -> str:
    """'it_IT.UTF-8', 'it-IT', 'Italian_Italy' → 'it' when supported; else English."""
    prefix = code.replace("-", "_").split("_")[0].split(".")[0].lower()
    if prefix in SUPPORTED:
        return prefix
    names = {"italian": "it", "english": "en"}
    return names.get(prefix, FALLBACK)


def resolve(cli: str | None, config_file: Path) -> str:
    """The language to use: CLI flag, BENCH_LANG, the saved setting, then the system's."""
    for choice in (cli, os.environ.get("BENCH_LANG"), saved_language(config_file)):
        if choice and choice != AUTO:
            if choice not in SUPPORTED:
                raise CatalogError(f"unsupported language {choice!r}: use one of {SUPPORTED}")
            return choice
    return system_language()


def saved_language(config_file: Path) -> str | None:
    value = config.read(config_file).get("lang")
    return str(value) if value else None


def save_language(config_file: Path, lang: str) -> None:
    if lang != AUTO and lang not in SUPPORTED:
        raise CatalogError(f"unsupported language {lang!r}: use one of {(*SUPPORTED, AUTO)}")
    config.write(config_file, "lang", lang)


_state = {"lang": FALLBACK}


def set_language(lang: str) -> None:
    if lang not in SUPPORTED:
        raise CatalogError(f"unsupported language {lang!r}")
    _state["lang"] = lang


def current() -> str:
    return _state["lang"]


def to_json(value: Any) -> Any:
    """The stored form of a text (recursively inside lists and parameters)."""
    if isinstance(value, Text):
        return {"key": value.key, "params": {k: to_json(v) for k, v in value.params.items()}}
    if isinstance(value, list | tuple):
        return [to_json(v) for v in value]
    return value


def from_json(value: Any) -> Any:
    """Inverse of to_json: stored texts become Text again (recursively)."""
    if (
        isinstance(value, dict)
        and set(value) == {"key", "params"}
        and isinstance(value["key"], str)
    ):
        return Text(value["key"], {k: from_json(v) for k, v in value["params"].items()})
    if isinstance(value, list):
        return [from_json(v) for v in value]
    return value
