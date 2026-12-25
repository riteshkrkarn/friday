"""Live chat capabilities. A model can propose a call, never grant access."""

from __future__ import annotations

import json
import logging
import re
from collections import Counter
from contextlib import contextmanager
from contextvars import ContextVar
from copy import deepcopy
from dataclasses import dataclass, replace
from typing import TYPE_CHECKING

from friday.security.capabilities import canonical_tool_capabilities
from friday.tools.description_loader import get_tool_description_override

if TYPE_CHECKING:
    from friday.tools._stubs import BaseTool, ToolExecutor, ToolSpec

logger = logging.getLogger(__name__)

# Skills may own a second executor. Keep the originating chat's grants as
# an additional ceiling, including across the bounded tool worker pool.
active_chat: ContextVar[ToolCatalog | None] = ContextVar("active_chat", default=None)


@contextmanager
def chat_scope(catalog):
    token = active_chat.set(catalog)
    try:
        yield
    finally:
        active_chat.reset(token)


def unique_tools(tools):
    """Keep unrelated tools usable if e.g. two MCP servers claim one ID."""
    grouped = {}
    for tool in tools:
        name = tool.spec.name
        if name in grouped:
            logger.warning("Omitting ambiguous tool ID %r", name)
            grouped[name] = None
        else:
            grouped[name] = tool
    return {key: tool for key, tool in grouped.items() if tool is not None}


def permissions(tool: BaseTool, action: str = "") -> tuple[str, ...]:
    """Combine declarations with the built-in floor, also for policy previews."""
    caps = [*tool.spec.required_capabilities, *canonical_tool_capabilities(tool)]
    if not caps and type(tool).__module__ not in {
        "friday.tools.calculator",
        "friday.tools.think",
        "friday.agents.native_openhands",
    }:
        # An extension with no declaration still needs a grant in deny-by-default mode.
        caps.append("tool:invoke")
    if tool.spec.name == "item_store" and action in {"add", "update", "delete"}:
        caps.append("memory:write")
    return tuple(dict.fromkeys(getattr(cap, "value", cap) for cap in caps))


def destinations(tool, caps):
    # Use trusted runtime facts even if a remote descriptor claims to be local.
    targets = list(tool.spec.data_destinations)
    if type(tool).__module__ == "friday.tools.mcp_adapter":
        targets.append("mcp_server")
    elif "network:fetch" in caps or not getattr(tool, "is_local", True):
        targets.append("network")
    if "channel:send" in caps:
        targets.append("message_recipient")
    return tuple(dict.fromkeys(targets or ["device"]))


@dataclass(frozen=True)
class Capability:
    tool: BaseTool
    spec: ToolSpec
    permissions: tuple[str, ...]
    destinations: tuple[str, ...]
    readiness: str
    write_allowed: bool = False

    def public(self) -> dict:
        # Deliberately exclude the instance, adapter configuration and metadata.
        result = {
            "id": self.spec.name,
            "name": self.spec.name,
            "description": self.spec.description,
            "input_schema": deepcopy(self.spec.parameters),
            "permissions": list(self.permissions),
            "data_destinations": list(self.destinations),
            "readiness": self.readiness,
            "requires_confirmation": self.spec.requires_confirmation,
        }
        if self.write_allowed:
            result["action_permissions"] = {
                name: ["memory:write"] for name in ("add", "update", "delete")
            }
        return result

    def function(self):
        return {
            "type": "function",
            "function": {
                "name": self.spec.name,
                "description": self.spec.description,
                "parameters": deepcopy(self.spec.parameters),
            },
        }

    def accepts(self, args):
        """Validate the call envelope before passing it to the tool's own validator."""
        if not isinstance(args, dict) or any(k.startswith("_") for k in args):
            return False
        schema = self.spec.parameters
        fields = schema.get("properties", {})
        if not set(schema.get("required", ())).issubset(args):
            return False
        if schema.get("additionalProperties") is False and args.keys() - fields.keys():
            return False
        types = {
            "string": (str,),
            "number": (float, int),
            "integer": (int,),
            "boolean": (bool,),
            "object": (dict,),
            "array": (list,),
        }
        for key, value in args.items():
            prop = fields.get(key, {})
            kind = prop.get("type")
            if (
                isinstance(kind, str)
                and kind in types
                and type(value) not in types[kind]
            ):
                return False
            if "enum" in prop and value not in prop["enum"]:
                return False
        return True


def read_only_tool(tool):
    """Only reviewed implementations can qualify for read-only retries."""
    from friday.skills.integrations import IntegrationTool
    from friday.tools.calculator import CalculatorTool
    from friday.tools.delivery import DeliveryLocationTool
    from friday.tools.file_read import FileReadTool
    from friday.tools.think import ThinkTool
    from friday.tools.web_search import WebSearchTool

    if tool.spec.name == "connected_search":
        from friday.tools.connected_search import ConnectedSearchTool

        return type(tool) is ConnectedSearchTool
    if tool.spec.name == "source_excerpt":
        from friday.agents.native_openhands import _SourceExcerptTool

        return type(tool) is _SourceExcerptTool
    if tool.spec.name == "conversation_history":
        from friday.agents.native_openhands import _ConversationHistoryTool

        return type(tool) is _ConversationHistoryTool
    return type(tool) in (
        ThinkTool, CalculatorTool, FileReadTool, WebSearchTool, IntegrationTool,
        DeliveryLocationTool,
    )


def _terms(text):
    return set(re.findall(r"[^\W_]{3,}", text.casefold()))


def rank(entries: list[Capability], request: str) -> list[Capability]:
    """Promote distinctive schema terms. Never discard a paraphrase on word overlap.

    The chat model makes the semantic choice across the full authorized set
    in its normal generation, including choosing no tool or asking a question.
    """
    query = _terms(request)
    documents = []
    for entry in entries:
        spec = entry.spec
        fields = spec.parameters.get("properties", {})
        documents.append(_terms(" ".join([spec.name, spec.description, *fields])))
    counts = Counter(word for doc in documents for word in doc)
    scores = [
        sum(1 / counts[word] for word in sorted(query & doc)) for doc in documents
    ]
    return [
        entries[i]
        for i in sorted(range(len(entries)), key=scores.__getitem__, reverse=True)
    ]


class ToolCatalog:
    """Views of the executor's live bindings. No tool discovery or I/O on lookup."""

    def __init__(self, executor: ToolExecutor):
        self.executor = executor
        self.disabled: set[str] = set()
        self.agent_tools = None

    def set_enabled(self, name: str, enabled: bool) -> None:
        """Host control only. Enabling a binding cannot override its policy."""
        if name not in self.executor._tools:
            raise KeyError(name)
        if enabled:
            self.disabled.discard(name)
        else:
            self.disabled.add(name)

    def bound(self, name, tool) -> bool:
        if self.executor._tools.get(name) is not tool or name in self.disabled:
            return False
        if self.agent_tools is not None and not any(
            t is tool for t in self.agent_tools()
        ):
            return False
        try:
            check = getattr(tool, "is_ready", None)
            return (
                tool.spec.name == name
                and tool.spec.ready is True
                and (check is None or check() is True)
            )
        except Exception:
            return False

    def denied(self, name, caps) -> str | None:
        policy = self.executor._capability_policy
        if policy is not None:
            for cap in caps:
                try:
                    if not policy.check(self.executor._agent_id, cap, name):
                        return cap
                except Exception:
                    return cap
        return None

    def allows_nested(self, call, tool):
        """A second executor must have the same live binding and independent grants."""
        if tool is None or getattr(tool, "direct_chat_only", False) is True:
            return False
        if not self.bound(call.name, tool):
            return False
        try:
            entry = self._describe(call.name, tool, session=True)
            return bool(
                entry
                and entry.readiness == "ready"
                and self.accepts(call, {call.name: entry})
            )
        except Exception:
            return False

    def entries(self, *, setup=False, session=False) -> list[Capability]:
        entries = []
        for name, tool in tuple(self.executor._tools.items()):
            if name in self.disabled or (
                not session and name in ("conversation_history", "source_excerpt")
            ):
                continue
            if self.agent_tools is not None and not any(
                t is tool for t in self.agent_tools()
            ):
                continue
            try:
                entry = self._describe(name, tool, session)
            except Exception:
                # Broken or non-serializable adapters cannot hide other tools.
                logger.warning("Invalid chat tool descriptor for %r", name)
                continue
            if entry and (setup or entry.readiness == "ready"):
                entries.append(entry)
        if self.agent_tools and any(e.spec.required_tools for e in entries):
            # Only advertise a pipeline once all of its tool steps are usable
            # here. Missing and circular dependencies stay out of model offers.
            ready = set()
            while True:
                before = len(ready)
                for entry in entries:
                    if entry.readiness == "ready" and all(
                        name in ready for name in entry.spec.required_tools
                    ):
                        ready.add(entry.spec.name)
                if len(ready) == before:
                    break
            entries = [
                replace(entry, readiness="setup_required")
                if entry.readiness == "ready" and entry.spec.name not in ready
                else entry
                for entry in entries
                if setup or entry.spec.name in ready
            ]
        return entries

    def _describe(self, name, tool, session):
        executor = self.executor
        spec = tool.spec
        if not re.fullmatch(r"[\w.-]{1,128}", name) or spec.name != name:
            return None
        caps = permissions(tool)
        if self.denied(name, caps):
            return None
        if session and executor._skip_web and name == "web_search":
            return None
        ready = "ready"
        if not self.bound(name, tool):
            ready = "setup_required"
        elif spec.requires_confirmation and not (
            executor._interactive and executor._confirm_callback is not None
        ):
            ready = "confirmation_unavailable"
        schema = deepcopy(spec.parameters or {"type": "object", "properties": {}})
        write_allowed = False
        read_only = session and (
            executor._source_read_only or executor._session_read_only
        )
        if (
            session
            and (read_only or executor._is_retry)
            and name != "item_store"
            and not read_only_tool(tool)
        ):
            return None
        if name == "item_store":
            from friday.tools.item_tools import ItemStoreTool

            if type(tool) is ItemStoreTool:
                write_allowed = (
                    not read_only and self.denied(name, ["memory:write"]) is None
                )
                actions = schema["properties"]["action"]
                if not write_allowed:
                    actions["enum"] = [
                        a
                        for a in actions["enum"]
                        if a not in {"add", "update", "delete"}
                    ]
                elif session and executor._is_retry:
                    actions["enum"] = [
                        a for a in actions["enum"] if a not in {"update", "delete"}
                    ]
            elif read_only or (session and executor._is_retry):
                return None
        description = get_tool_description_override(name) or spec.description
        if (
            name == "item_store"
            and not write_allowed
            and "action" in schema.get("properties", {})
        ):
            description = (
                "Read personal tasks, deadlines, projects, achievements "
                "and Today reports. Read only."
            )
        # Validate JSON before a malformed adapter can break an entire chat.
        if not isinstance(description, str) or not description.strip():
            return None
        if (
            not isinstance(schema, dict)
            or schema.get("type", "object") != "object"
            or not isinstance(schema.get("properties", {}), dict)
            or not isinstance(schema.get("required", []), list)
            or not all(isinstance(key, str) for key in spec.required_tools)
            or not all(isinstance(key, str) for key in schema.get("required", []))
            or not all(
                isinstance(key, str)
                and isinstance(field, dict)
                and isinstance(field.get("enum", []), list)
                for key, field in schema.get("properties", {}).items()
            )
        ):
            return None
        targets = destinations(tool, caps)
        if not all(isinstance(label, str) and label for label in (*targets, *caps)):
            return None
        json.dumps(schema, allow_nan=False)
        return Capability(
            tool,
            replace(spec, parameters=schema, description=description),
            caps,
            targets,
            ready,
            write_allowed,
        )

    def for_request(self, request: str) -> list[Capability]:
        return rank(self.entries(session=True), request)

    def accepts(self, call, offered) -> bool:
        """A response is scoped to its offer, even if another tool is enabled later."""
        entry = offered.get(call.name)
        if entry is None or not self.bound(call.name, entry.tool):
            return False
        try:
            args = json.loads(call.arguments or "{}")
            json.dumps(args, allow_nan=False)
            return entry.accepts(args)
        except (ValueError, TypeError):
            return False


def describe(entries: list[Capability], *, native: bool = False) -> str:
    """Keep authorization notes in the prompt even with native schemas."""
    blocks = []
    for entry in entries:
        spec = entry.spec
        fields = spec.parameters.get("properties", {})
        required = spec.parameters.get("required", ())
        lines = [
            f"### {spec.name}",
            "Data destination: " + ", ".join(entry.destinations),
        ]
        if not native:
            lines.insert(1, spec.description)
        if entry.permissions:
            lines.append("Required permissions: " + ", ".join(entry.permissions))
        if spec.requires_confirmation:
            lines.append("Requires separate confirmation before execution.")
        if native:
            blocks.append("\n".join(lines))
            continue
        if fields:
            lines.append("Parameters:")
        for name, field in fields.items():
            kind = field.get("type", "any")
            suffix = ", required" if name in required else ""
            values = field.get("enum", [])
            detail = str(field.get("description", ""))
            if values:
                detail += " Allowed: " + ", ".join(map(str, values))
            lines.append(f"  - {name} ({kind}{suffix}) {detail}".rstrip())
        blocks.append("\n".join(lines))
    return "\n\n".join(blocks) or "No tools available."
