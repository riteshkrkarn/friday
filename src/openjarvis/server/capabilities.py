"""Report the capabilities exposed by the running Friday server."""

from __future__ import annotations

from typing import Any


def capability_snapshot(app: Any, *, use_agent: bool = True) -> dict:
    """Describe current chat tools and separately accessible product features."""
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
    choices = personal.options() if personal is not None else {}
    return {
        "agent": getattr(agent, "agent_id", None),
        "chat_tools": tools,
        "features": {
            "personal_items": "/v1/items" in routes,
            "morning_brief": "/v1/brief" in routes,
            "reminders": "/v1/reminders" in routes,
            "repetition_rules": "/v1/repetitions/rules" in routes,
            "deep_research": "/api/research" in routes,
            "data_sources": "/v1/connectors" in routes,
            "managed_agents": getattr(state, "agent_manager", None) is not None,
            "voice_capture": bool(
                getattr(state, "friday_capture_status", {}).get("active", False)
            ),
            "daily_reminders_running": bool(
                getattr(getattr(state, "friday_reminder_scheduler", None), "is_running", False)
            ),
            "memory_recall_enabled": bool(
                (choices.get("recall") and choices.get("cloud")) or
                getattr(memory, "context_from_memory", False)
                and (
                    getattr(state, "memory_backend", None) is not None
                    or getattr(state, "memory_service", None) is not None
                )
            ),
            "automatic_memory_enabled": bool(
                choices.get("capture") or getattr(getattr(state, "memory_service", None), "is_running", False)
            ),
        },
    }


def capability_instructions(snapshot: dict) -> str:
    """Build a concise, runtime-specific description for the assistant."""
    tool_lines = [
        f"- {tool['name']}"
        for tool in snapshot["chat_tools"]
    ]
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
        "Tools exposed to this chat (tool access may still require credentials or permission):\n"
        + ("\n".join(tool_lines) if tool_lines else "- None")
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
