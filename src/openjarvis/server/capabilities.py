"""Report the capabilities exposed by the running Friday server."""

from __future__ import annotations

from typing import Any


def capability_snapshot(
    app: Any, *, use_agent: bool = True, use_personal_memory: bool = True
) -> dict:
    """Describe current chat tools and separately accessible product features."""
    from openjarvis.agents.native_openhands import NativeOpenHandsAgent
    from openjarvis.agents.prompt_loader import load_system_prompt_override
    from openjarvis.agents.specialists.routing import MAX_LINKS
    from openjarvis.tools.item_tools import ItemStoreTool
    from openjarvis.tools.web_search import WebSearchTool

    state = app.state
    agent = getattr(state, "agent", None) if use_agent else None
    tools = []
    for tool in getattr(agent, "_tools", ()) or ():
        spec = getattr(tool, "spec", None)
        name = getattr(spec, "name", None)
        if isinstance(name, str) and name:
            tools.append({"name": name})
    tools.sort(key=lambda tool: tool["name"])
    routes = {getattr(route, "path", "") for route in app.routes}
    config = getattr(state, "config", None)
    memory = getattr(config, "agent", None)
    personal = getattr(state, "personal_memory", None)
    choices = personal.options() if personal is not None and use_personal_memory else {}
    mapping = getattr(getattr(agent, "_executor", None), "_tools", {})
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
        "features": {
            "personal_items": "/v1/items" in routes,
            "text_capture": "/v1/items/capture" in routes,
            "personal_memory": personal is not None,
            "daily_chat": daily,
            "morning_brief": "/v1/brief" in routes,
            "reminders": "/v1/reminders/preview" in routes,
            "repetition_rules": "/v1/repetitions/rules" in routes,
            "deep_research": "/api/research" in routes,
            "data_sources": "/v1/connectors" in routes,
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


def workflow_access(snapshot, choices):
    features = snapshot["features"]
    chat = []
    elsewhere = []
    setup = []
    if features["daily_chat"]:
        chat.extend(
            [
                "List, create, update and remove personal items",
                "Capture one item and verify it in Today",
                "Morning brief using saved section preferences",
                "Preview deadlines and portfolio reminders without sending",
                "Review suggestions and scheduled reminder activity",
                "Read unread reminder notifications and pending routine suggestions",
            ]
        )
    specialists = snapshot.get("specialists", {})
    if "workload" in specialists:
        chat.append(
            "Use read-only specialists for workload, planning and "
            "portfolio reviews. Try “Plan my week in 3 sessions” "
            "or “Prepare my weekly review”."
        )
    if "research" in specialists:
        chat.append(
            "Research up to three links. Try “Compare these opportunities: "
            "<links>”. Selected page excerpts may go to the cloud model."
        )
    if features["personal_items"]:
        elsewhere.append("Today · manage tasks, projects, achievements and hackathons")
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
    if features["managed_agents"]:
        elsewhere.append("Managed agents interface")
    return {"chat": chat, "elsewhere": elsewhere, "setup": setup}


def describe_workflows(snapshot):
    groups = snapshot["workflows"]
    lines = []
    for key, title in (
        ("chat", "In this chat"),
        ("elsewhere", "Elsewhere in Friday"),
        ("setup", "Needs setup"),
    ):
        entries = list(groups[key])
        if key == "chat":
            entries.extend(t["name"] for t in snapshot["chat_tools"])
        if entries:
            lines.append("**" + title + "**\n\n" + "\n".join("- " + e for e in entries))
    lines.append(
        "A reminder preview sends nothing. Email and Telegram require configured "
        "channels. Saving a task does not schedule a one-time reminder."
    )
    return "\n\n".join(lines)


def capability_instructions(snapshot: dict) -> str:
    """Build a concise, runtime-specific description for the assistant."""
    tool_lines = [f"- {tool['name']}" for tool in snapshot["chat_tools"]]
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
    return (
        "Friday runtime capabilities for this request:\n"
        "Tools exposed to this chat (tool access may still require "
        "credentials or permission):\n"
        + ("\n".join(tool_lines) if tool_lines else "- None")
        + ("\n" + describe_workflows(snapshot) if "workflows" in snapshot else "")
        + "\nProduct features accessible elsewhere, not necessarily as chat tools:\n"
        + "\n".join(feature_lines)
        + "\nConnected sources, email and Telegram require separate configuration; "
        "do not claim they are connected without evidence. Explain capabilities "
        "accurately when asked. For a broad question about your abilities, cover "
        "chat tools, personal items, briefs, reminders, routine suggestions, "
        "research, data sources, agents, voice capture, and memory when listed "
        "above. Explain which are available in chat, elsewhere, or need setup. "
        "Do not claim to have completed an action "
        "unless its tool result confirms success."
    )
