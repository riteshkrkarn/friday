"""Report the capabilities exposed by the running Friday server."""

from __future__ import annotations

import re
from typing import Any


def capability_snapshot(
    app: Any, *, use_agent: bool = True, use_personal_memory: bool = True
) -> dict:
    """Describe current chat tools and separately accessible product features."""
    from friday.agents.native_openhands import NativeOpenHandsAgent
    from friday.agents.prompt_loader import load_system_prompt_override
    from friday.agents.specialists.routing import MAX_LINKS
    from friday.tools.catalog import ToolCatalog
    from friday.tools.item_tools import ItemStoreTool
    from friday.tools.web_search import WebSearchTool

    state = app.state
    agent = getattr(state, "agent", None) if use_agent else None
    catalog = getattr(getattr(agent, "_executor", None), "catalog", None)
    entries = catalog.entries(setup=True) if isinstance(catalog, ToolCatalog) else []
    ready = [entry for entry in entries if entry.readiness == "ready"]
    tools = sorted((entry.public() for entry in ready), key=lambda tool: tool["id"])
    routes = {getattr(route, "path", "") for route in app.routes}
    config = getattr(state, "config", None)
    memory = getattr(config, "agent", None)
    personal = getattr(state, "personal_memory", None)
    choices = personal.options() if personal is not None and use_personal_memory else {}
    mapping = {entry.spec.name: entry.tool for entry in ready}
    item_tool = mapping.get("item_store")
    native = type(agent) is NativeOpenHandsAgent
    standard = (
        native
        and agent._can_direct_lookup()
        and not load_system_prompt_override("native_openhands")
    )
    daily = standard and type(item_tool) is ItemStoreTool
    specialists = {}
    if daily:
        specialists.update(
            {
                "workload": {"reads": ["open", "in_progress"]},
                "portfolio": {"reads": ["completed portfolio updates pending"]},
                "planner": {"reads": ["verified workload", "optional research"]},
            }
        )
        server = getattr(config, "server", None)
        if getattr(server, "planning_interpreter", False) is True:
            specialists["planner"]["cloud_input"] = (
                "planning request and relevant user turns when interpretation is needed"
            )
    if standard and type(mapping.get("web_search")) is WebSearchTool:
        specialists["research"] = {
            "reads": ["supplied links"],
            "max_sources": MAX_LINKS,
            "cloud_input": "selected page passages",
        }
    snapshot = {
        "specialists": specialists,
        "agent": getattr(agent, "agent_id", None),
        "chat_tools": tools,
        "unavailable_tools": [
            {"id": entry.spec.name, "readiness": entry.readiness}
            for entry in entries
            if entry.readiness != "ready"
        ],
        "features": {
            "personal_items": "/v1/items" in routes,
            "hackathon_discovery": "/v1/hackathons/refresh" in routes,
            "text_capture": "/v1/items/capture" in routes,
            "personal_memory": personal is not None,
            "daily_chat": daily,
            "morning_brief": "/v1/brief" in routes,
            "reminders": "/v1/reminders/preview" in routes,
            "repetition_rules": "/v1/repetitions/rules" in routes,
            "deep_research": "/api/research" in routes,
            "data_sources": "/v1/connectors" in routes,
            "github_skills": getattr(state, "repository_skills", None) is not None,
            "managed_agents": getattr(state, "agent_manager", None) is not None,
            "voice_capture": bool(
                getattr(state, "friday_capture_status", {}).get("active", False)
            ),
            "daily_reminders_running": bool(
                getattr(
                    getattr(state, "friday_reminder_scheduler", None),
                    "is_running",
                    False,
                )
            ),
            "memory_recall_enabled": bool(
                (choices.get("recall") and choices.get("cloud"))
                or getattr(memory, "context_from_memory", False)
                and (
                    getattr(state, "memory_backend", None) is not None
                    or getattr(state, "memory_service", None) is not None
                )
            ),
            "automatic_memory_enabled": bool(
                choices.get("capture")
                or getattr(getattr(state, "memory_service", None), "is_running", False)
            ),
        },
    }
    snapshot["workflows"] = workflow_access(snapshot, choices if agent else {})
    return snapshot


def _tool_setup(snapshot):
    setup = []
    for unavailable in snapshot.get("unavailable_tools", ()):
        if unavailable["id"] == "connected_search":
            setup.append("Select Gmail labels or Notion pages and sync in Data Sources")
            continue
        why = (
            "needs a confirmation channel"
            if unavailable["readiness"] == "confirmation_unavailable"
            else "needs setup"
        )
        setup.append(f"`{unavailable['id']}` {why}")
    return setup


def workflow_access(snapshot, choices):
    features = snapshot["features"]
    chat = []
    elsewhere = []
    setup = _tool_setup(snapshot)
    if features["daily_chat"]:
        items = next(t for t in snapshot["chat_tools"] if t["id"] == "item_store")
        if items.get("action_permissions"):
            chat.extend(
                [
                    "List, create, update and remove personal items",
                    "Capture one item and verify it in Today",
                ]
            )
        else:
            chat.append("Read personal items in Today")
        chat.extend(
            [
                "Morning brief using saved section preferences",
                "Preview deadlines and portfolio reminders without sending",
                "Review suggestions and scheduled reminder activity",
                "Read unread reminder notifications and pending routine suggestions",
            ]
        )
    specialists = snapshot.get("specialists", {})
    if any(tool["id"] == "connected_search" for tool in snapshot.get("chat_tools", [])):
        chat.append(
            "Combine synced email and notes with a day plan and a reply for review. "
            "Draft saving requires separate Gmail access and approval in Chat. "
            "Friday cannot send the reply."
        )
    if "workload" in specialists:
        chat.append(
            "Use read-only specialists for workload, planning and "
            "portfolio reviews. Try “Plan my week in 3 sessions” "
            "or “Prepare my weekly review”. Follow up with “Actually, "
            "make it two” or “What about tomorrow?” in the same chat."
        )
        if "cloud_input" in specialists.get("planner", {}):
            chat.append(
                "For unclear planning requests, the chat model may interpret "
                "your request and relevant recent user messages."
            )
    if "research" in specialists:
        chat.append(
            "Research up to three links. Try “Compare these opportunities: "
            "<links>”. Selected page excerpts may go to the cloud model."
        )
    if features["personal_items"]:
        elsewhere.append("Today · manage tasks, projects, achievements and hackathons")
    if features.get("hackathon_discovery"):
        elsewhere.append(
            "Hackathons · discover Devpost and Devfolio events and set daily alerts"
        )
        if features["daily_chat"]:
            chat.append(
                "Read saved discovery results. Try “Show my hackathon matches”."
            )
    if features["morning_brief"]:
        elsewhere.append("Today · choose morning brief sections")
    if features["repetition_rules"]:
        elsewhere.append("Today · review routines, edit schedules and set quiet hours")
    if features["reminders"]:
        elsewhere.append("Today · read and acknowledge reminder notifications")
        if not features["daily_reminders_running"]:
            setup.append("Daily scheduler is stopped")
        else:
            elsewhere.append("Daily reminder scheduler is running")
    if features["text_capture"]:
        elsewhere.append("API · extract an item from text")
    if features["personal_memory"]:
        elsewhere.append(
            "Settings · review, correct, share or forget personal memories"
        )
        if choices.get("capture"):
            chat.append("Save private memories with Remember that")
        elif choices:
            setup.append("Enable capture in Settings to save memories from chat")
        if choices.get("cloud") and choices.get("recall"):
            chat.append("Recall confirmed, individually shared memories")
        elif choices:
            setup.append("Shared chat recall needs cloud processing and recall enabled")
    if not features["voice_capture"]:
        setup.append("Voice capture listener is inactive")
    else:
        elsewhere.append("Windows · voice capture hotkey")
    if features["deep_research"]:
        elsewhere.append("Deep Research · research mode")
    if features["data_sources"]:
        elsewhere.append("Settings · configure data sources")
    if features.get("github_skills"):
        chat.append("Paste a public GitHub repository link to review skills")
        elsewhere.append("Skills · approve, test, update or disable GitHub skills")
    if features["managed_agents"]:
        elsewhere.append("Managed agents interface")
    return {"chat": chat, "elsewhere": elsewhere, "setup": setup}


_REMINDER_RULES = (
    "A reminder preview sends nothing. Email and Telegram require configured "
    "channels. Saving a task does not schedule a one-time reminder."
)


def describe_workflows(snapshot, *, include_tools=True, tools_only=False):
    groups = (
        {"chat": [], "elsewhere": [], "setup": _tool_setup(snapshot)}
        if tools_only
        else snapshot["workflows"]
    )
    lines = []
    for key, title in (
        ("chat", "Tools available in Chat" if tools_only else "In this chat"),
        ("elsewhere", "Elsewhere in Friday"),
        ("setup", "Needs setup"),
    ):
        entries = list(groups[key])
        if key == "chat" and include_tools:
            for tool in snapshot["chat_tools"]:
                # The descriptions are data. Keep untrusted Markdown inert.
                description = " ".join(tool["description"].split()).split(". ")[0]
                if len(description) > 180:
                    description = description[:180].rsplit(" ", 1)[0] + "…"
                description = re.sub(r"([\\`*_<>\[\]~|&])", r"\\\1", description)
                targets = ", ".join(
                    target.replace("_", " ") for target in tool["data_destinations"]
                )
                targets = " ".join(targets.split()).replace("`", "’")
                entries.append(
                    f"`{tool['name']}` — {description.rstrip('.')} · `{targets}`"
                )
            if not snapshot["chat_tools"]:
                entries.append("No tools are available for this chat.")
        if entries:
            lines.append("**" + title + "**\n\n" + "\n".join("- " + e for e in entries))
    if include_tools and snapshot["chat_tools"]:
        lines.append("Tool results may also be sent to the selected chat model.")
    if not tools_only:
        lines.append(_REMINDER_RULES)
    return "\n\n".join(lines)


def _capability_directory(snapshot: dict) -> str:
    features = snapshot["features"]
    feature_lines = [
        f"- {label}: {'available' if features[key] else 'not currently available'}"
        for key, label in (
            ("personal_items", "Personal items in Today"),
            ("morning_brief", "Morning brief in Today"),
            ("reminders", "Reminder interface"),
            ("repetition_rules", "Routine suggestions in Today"),
            ("deep_research", "Deep Research"),
            ("data_sources", "Data Sources settings"),
            ("managed_agents", "Managed agents"),
            ("voice_capture", "Windows voice capture listener"),
            ("daily_reminders_running", "Daily reminder scheduler"),
            ("memory_recall_enabled", "Memory recall in chat"),
            ("automatic_memory_enabled", "Automatic memory service"),
        )
    ]
    workflows = (
        "\n" + describe_workflows(snapshot, include_tools=False)
        if "workflows" in snapshot
        else ""
    )
    return (
        workflows
        + "\nProduct features accessible elsewhere, not necessarily as chat tools:\n"
        + "\n".join(feature_lines)
    )


def capability_instructions(snapshot: dict, *, include_directory: bool = True) -> str:
    """Keep authorization and reporting instructions in both prompt variants."""
    tool_lines = [f"- {tool['name']}" for tool in snapshot["chat_tools"]]
    native = snapshot.get("agent") == "native_openhands" and "workflows" in snapshot
    if native:
        # The native agent refreshes the actual list before each model call.
        # The separate retry fingerprint still includes the original names.
        tool_lines = ["- Use only the current tool list supplied with this request."]
    return (
        "Friday runtime capabilities for this request:\n"
        "Tools exposed to this chat (tool access may still require "
        "credentials or permission):\n"
        + ("\n".join(tool_lines) if tool_lines else "- None")
        + (
            _capability_directory(snapshot)
            if include_directory or not native
            else "\n" + _REMINDER_RULES
        )
        + "\nConnected sources, email and Telegram require separate configuration; "
        "do not claim they are connected without evidence. Explain capabilities "
        "accurately when asked. For a broad question about your abilities, cover "
        "chat tools, personal items, briefs, reminders, routine suggestions, "
        "research, data sources, agents, voice capture, and memory when listed "
        "above. Explain which are available in chat, elsewhere, or need setup. "
        "Do not claim to have completed an action "
        "unless its tool result confirms success."
    )
