"""Existing Friday installs must keep their configuration and runtime state."""

import importlib

from friday._environment import setting


def test_legacy_imports_share_identity():
    for suffix in ("", ".core.registry", ".cli", ".tools.item_tools"):
        assert importlib.import_module(
            "openjarvis" + suffix
        ) is importlib.import_module("friday" + suffix)
    from friday import Friday
    from openjarvis import Jarvis

    assert Friday is Jarvis


def test_prefer_friday_over_legacy_environment(monkeypatch):
    monkeypatch.setenv("OPENJARVIS_API_KEY", "old")
    monkeypatch.delenv("FRIDAY_API_KEY", raising=False)
    assert setting("API_KEY") == "old"
    monkeypatch.setenv("FRIDAY_API_KEY", "new")
    assert setting("API_KEY") == "new"


def test_registry_reset_preserves_research_and_receipt_classes():
    from friday.agents.tool_resolver import ensure_registries_populated
    from friday.core.registry import ToolRegistry
    from friday.tools.item_tools import ItemStoreTool
    from friday.tools.web_search import WebSearchTool

    ToolRegistry.clear()
    ensure_registries_populated()
    assert ToolRegistry.get("item_store") is ItemStoreTool
    assert ToolRegistry.get("web_search") is WebSearchTool


def test_old_checkout_path_follows_rename_but_preserves_custom_config(
    tmp_path, monkeypatch
):
    original = tmp_path / "configs" / "openjarvis" / "config.toml"
    current = tmp_path / "configs" / "friday" / "config.toml"
    current.parent.mkdir(parents=True)
    current.touch()
    monkeypatch.delenv("FRIDAY_CONFIG", raising=False)
    monkeypatch.setenv("OPENJARVIS_CONFIG", str(original))
    assert setting("CONFIG") == str(current)
    original.parent.mkdir()
    original.touch()
    assert setting("CONFIG") == str(original)
