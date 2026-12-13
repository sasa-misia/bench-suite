"""The saved settings, `.bench/config.json`: one JSON object, one value per setting."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any


def read(file: Path) -> dict[str, Any]:
    """Every saved setting ({} when none was saved). A damaged file raises: it is the user's."""
    if not file.is_file():
        return {}
    data = json.loads(file.read_text(encoding="utf-8"))
    if not isinstance(data, dict):
        raise ValueError(f"{file}: expected a JSON object")
    return data


def write(file: Path, name: str, value: Any) -> None:
    file.parent.mkdir(parents=True, exist_ok=True)
    text = json.dumps({**read(file), name: value}, indent=2, ensure_ascii=False)
    tmp = file.with_suffix(".tmp")  # an interruption must not damage the other settings
    tmp.write_text(text + "\n", encoding="utf-8")
    tmp.replace(file)
