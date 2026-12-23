# Modified by the Friday project from OpenJarvis. See NOTICE and LICENSE.
"""Tools primitive — tool system with ABC interface and built-in tools."""

from __future__ import annotations

import importlib
import logging

from friday.core.registry import ToolRegistry
from friday.tools._stubs import BaseTool, ToolExecutor, ToolSpec

logger = logging.getLogger(__name__)

# Import built-in tools to trigger @ToolRegistry.register() decorators.
# Each is wrapped in try/except so the package loads even before the
# individual tool modules are created or if optional dependencies are missing.
_BUILTIN_TOOL_MODULES = (
    "calculator",
    "think",
    "retrieval",
    "llm_tool",
    "file_read",
    "web_search",
    "weather",
    "fx_macro",
    "code_interpreter",
    "code_interpreter_docker",
    "repl",
    "storage_tools",
    "mcp_adapter",
    "channel_tools",
    "http_request",
    "docker_shell_exec",
    "shell_exec",
    "memory_manage",
    "user_profile_manage",
    "skill_manage",
    "file_write",
    "apply_patch",
    "git_tool",
    "db_query",
    "pdf_tool",
    "image_tool",
    "audio_tool",
    "knowledge_tools",
    "text_to_speech",
    "digest_collect",
    "scan_chunks",
    "knowledge_sql",
    "apple_calendar",
    "knowledge_search",
    "browser",
    "browser_axtree",
    "proactive_tools",
    "item_tools",
)

for _name in _BUILTIN_TOOL_MODULES:
    try:
        importlib.import_module(f"friday.tools.{_name}")
    except ImportError as _exc:
        logger.debug("Optional tool %s not loaded: %s", _name, _exc)

# Preserve the decorated classes across registry resets. Re-executing modules
# would invalidate the type checks used to authorize research and task receipts.
_BUILTIN_MODULES = {f"{__name__}.{name}" for name in _BUILTIN_TOOL_MODULES}
_BUILTIN_TOOLS = tuple(
    (name, tool)
    for name, tool in ToolRegistry.items()
    if getattr(tool, "__module__", "") in _BUILTIN_MODULES
)


def restore_builtin_tools() -> None:
    for name, tool in _BUILTIN_TOOLS:
        if not ToolRegistry.contains(name):
            ToolRegistry.register_value(name, tool)


__all__ = ["BaseTool", "ToolExecutor", "ToolSpec"]
