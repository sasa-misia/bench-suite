"""Licences of the app's crates (scripts/licenses.py): what is allowed, and the published text."""

from __future__ import annotations

import doctest
from pathlib import Path

import pytest
from scripts import licenses


def test_the_examples_in_the_script() -> None:
    result = doctest.testmod(licenses)
    assert result.attempted and not result.failed


def test_slint_is_allowed_only_under_its_royalty_free_licence() -> None:
    assert licenses.is_allowed("GPL-3.0-only OR LicenseRef-Slint-Royalty-free-2.0")
    assert not licenses.is_allowed("GPL-3.0-only")


def test_a_crate_without_its_licence_text_is_an_error(tmp_path: Path) -> None:
    crate = {
        "name": "a", "version": "1.0", "repository": "https://x.org/a", "license": "MIT",
        "manifest_path": str(tmp_path / "Cargo.toml"), "id": "a",
    }  # fmt: skip
    (tmp_path / "GPL-3.0-only.txt").write_text("not the licence chosen", "utf-8")
    with pytest.raises(ValueError, match="no licence text"):
        licenses.texts_of(crate, {})
    (tmp_path / "LICENSE").write_text("Copyright A", "utf-8")
    texts, _ = licenses.texts_of(crate, {})
    assert texts == ["Copyright A"]
    assert "a 1.0" in licenses.document([crate], {"a": texts})


def test_every_text_added_by_hand_names_its_project() -> None:
    assert licenses.collected_texts()
