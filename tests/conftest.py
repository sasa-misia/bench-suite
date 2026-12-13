"""Shared fixtures."""

from __future__ import annotations

import pytest

from benchsuite.core import i18n

# Texts of the synthetic "demo" domain used by core tests (not part of the real catalogs).
DEMO_TEXTS = {
    "domain.demo.title": "Demo",
    "domain.demo.summary": "test domain",
    "tool.demo": "Demo tool",
    **{
        f"bench.demo.{b}.{p}": b
        for b in ("ok", "skip", "fail", "deep", "other_os", "optin", "own")
        for p in ("title", "what")
    },
}


@pytest.fixture
def demo_catalog(monkeypatch: pytest.MonkeyPatch) -> None:
    """The real catalogs plus the texts of the synthetic demo domain."""
    real = i18n.catalog

    def with_demo(lang: str) -> dict[str, str]:
        return {**real(lang), **DEMO_TEXTS}

    monkeypatch.setattr(i18n, "catalog", with_demo)
    monkeypatch.setattr("benchsuite.report.blocks.catalog", with_demo)
