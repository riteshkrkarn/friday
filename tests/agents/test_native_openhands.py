# Modified by the Friday project from OpenJarvis. See NOTICE and LICENSE.
"""Tests for NativeOpenHandsAgent (formerly OpenHandsAgent)."""

from __future__ import annotations

from unittest.mock import MagicMock

from friday.agents._stubs import AgentContext
from friday.agents.native_openhands import NativeOpenHandsAgent
from friday.core.events import EventBus, EventType
from friday.core.registry import AgentRegistry
from friday.core.types import Conversation, Message, Role, ToolCall, ToolResult
from friday.tools._stubs import BaseTool, ToolSpec

# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


class _CodeInterpreterStub(BaseTool):
    """Stub code_interpreter tool for testing."""

    tool_id = "code_interpreter"

    @property
    def spec(self) -> ToolSpec:
        return ToolSpec(
            name="code_interpreter",
            description="Execute Python code.",
            parameters={
                "type": "object",
                "properties": {"code": {"type": "string"}},
                "required": ["code"],
            },
        )

    def execute(self, **params) -> ToolResult:
        code = params.get("code", "")
        # Simple simulation: if it contains print(), capture the content
        if "print(" in code:
            import re

            match = re.search(r"print\((.+?)\)", code)
            if match:
                try:
                    val = eval(match.group(1))  # noqa: S307
                    return ToolResult(
                        tool_name="code_interpreter",
                        content=str(val),
                        success=True,
                    )
                except Exception:
                    pass
        return ToolResult(
            tool_name="code_interpreter",
            content=f"Executed: {code}",
            success=True,
        )


class _CalculatorStub(BaseTool):
    tool_id = "calculator"

    @property
    def spec(self) -> ToolSpec:
        return ToolSpec(
            name="calculator",
            description="Math calculator.",
            parameters={
                "type": "object",
                "properties": {"expression": {"type": "string"}},
                "required": ["expression"],
            },
        )

    def execute(self, **params) -> ToolResult:
        expr = params.get("expression", "0")
        try:
            val = eval(expr)  # noqa: S307
        except Exception as e:
            return ToolResult(tool_name="calculator", content=str(e), success=False)
        return ToolResult(tool_name="calculator", content=str(val), success=True)


def _engine_response(content, **extra):
    base = {
        "content": content,
        "usage": {"prompt_tokens": 10, "completion_tokens": 5, "total_tokens": 15},
        "model": "test-model",
        "finish_reason": "stop",
    }
    base.update(extra)
    return base


def test_native_prompt_has_one_schema_and_retains_permissions():
    engines = []
    for model in ("unknown", "groq/openai/gpt-oss-120b"):
        engine = MagicMock()
        engine.generate.return_value = _engine_response("four")
        agent = NativeOpenHandsAgent(engine, model, tools=[_CalculatorStub()])
        assert agent.run("How much is two plus two?").content == "four"
        engines.append(engine.generate.call_args)
    text, native = engines
    assert text.kwargs["tools"] == native.kwargs["tools"]
    assert text.kwargs["tools"][0]["function"]["description"] == "Math calculator."
    assert "Math calculator." in text.args[0][0].text
    assert "Math calculator." not in native.args[0][0].text
    assert "Data destination:" in native.args[0][0].text
    assert "calculator" in native.args[0][0].text


def test_repeated_evidence_keeps_pairing_citation_correction_and_receipt():
    agent = NativeOpenHandsAgent(MagicMock(), "unknown")
    evidence = "https://example.test/ " + "evidence " * 100
    messages = [
        Message(role=Role.USER, content="Never edit anything"),
        Message(role=Role.TOOL, name="web_search", tool_call_id="one", content=evidence),
        Message(role=Role.TOOL, name="web_search", tool_call_id="two", content=evidence),
        Message(role=Role.TOOL, name="item_store", tool_call_id="three", content="saved id 4"),
        Message(role=Role.USER, content="Actually, only show the citation"),
    ]
    result = agent._truncate_if_needed(messages, max_prompt_tokens=400)
    assert [m.tool_call_id for m in result[1:4]] == ["one", "two", "three"]
    assert "Identical result" in result[1].text
    assert result[2].text == evidence and result[3].text == "saved id 4"
    assert result[0].text == "Never edit anything"
    assert result[-1].text == "Actually, only show the citation"


# ---------------------------------------------------------------------------
# Registration tests
# ---------------------------------------------------------------------------


class TestNativeOpenHandsRegistration:
    def test_registration(self):
        AgentRegistry.register_value("native_openhands", NativeOpenHandsAgent)
        assert AgentRegistry.contains("native_openhands")

    def test_agent_id(self):
        engine = MagicMock()
        engine.engine_id = "mock"
        agent = NativeOpenHandsAgent(engine, "test-model")
        assert agent.agent_id == "native_openhands"

    def test_accepts_tools(self):
        assert NativeOpenHandsAgent.accepts_tools is True


# ---------------------------------------------------------------------------
# Agent execution tests
# ---------------------------------------------------------------------------


class TestNativeOpenHandsAgent:
    def test_truncate_handles_none_content_tool_call_turn(self):
        """Tool-call assistant turns may carry content=None."""
        engine = MagicMock()
        engine.engine_id = "mock"
        agent = NativeOpenHandsAgent(engine, "test-model")
        messages = [
            Message(role=Role.USER, content="hi"),
            Message(
                role=Role.ASSISTANT,
                content=None,  # type: ignore[arg-type]
                tool_calls=[ToolCall(id="call_1", name="calculator", arguments="{}")],
            ),
        ]

        assert agent._truncate_if_needed(messages) == messages

    def test_native_tool_call_with_none_content_does_not_crash(self):
        """Native tool-call responses may omit assistant text content."""
        engine = MagicMock()
        engine.engine_id = "mock"
        engine.generate.side_effect = [
            _engine_response(
                None,
                tool_calls=[
                    {
                        "id": "call_1",
                        "name": "calculator",
                        "arguments": '{"expression": "2+2"}',
                    }
                ],
            ),
            _engine_response("The result is 4."),
        ]
        agent = NativeOpenHandsAgent(
            engine,
            "test-model",
            tools=[_CalculatorStub()],
        )

        result = agent.run("What is 2+2?")

        assert result.content == "The result is 4."
        assert result.turns == 2
        assert [tr.content for tr in result.tool_results] == ["4"]

    def test_simple_response(self):
        """No code -> direct answer."""
        engine = MagicMock()
        engine.engine_id = "mock"
        engine.generate.return_value = _engine_response("The answer is 42.")
        bus = EventBus(record_history=True)
        agent = NativeOpenHandsAgent(engine, "test-model", bus=bus)
        result = agent.run("What is the meaning of life?")
        assert result.content == "The answer is 42."
        assert result.turns == 1
        assert result.tool_results == []

    def test_code_generation_execution(self):
        """Turn 1: returns code block -> code_interpreter executed. Turn 2: final."""
        engine = MagicMock()
        engine.engine_id = "mock"
        engine.generate.side_effect = [
            _engine_response("Let me calculate:\n```python\nprint(2+2)\n```"),
            _engine_response("The result is 4."),
        ]
        agent = NativeOpenHandsAgent(
            engine,
            "test-model",
            tools=[_CodeInterpreterStub()],
        )
        result = agent.run("What is 2+2?")
        assert result.content == "The result is 4."
        assert result.turns == 2
        assert len(result.tool_results) == 1
        assert result.tool_results[0].tool_name == "code_interpreter"

    def test_multi_step_code(self):
        """Multiple code blocks across turns."""
        engine = MagicMock()
        engine.engine_id = "mock"
        engine.generate.side_effect = [
            _engine_response("Step 1:\n```python\nprint(1+1)\n```"),
            _engine_response("Step 2:\n```python\nprint(3*3)\n```"),
            _engine_response("First was 2, second was 9."),
        ]
        agent = NativeOpenHandsAgent(
            engine,
            "test-model",
            tools=[_CodeInterpreterStub()],
        )
        result = agent.run("Two calculations")
        assert result.turns == 3
        assert len(result.tool_results) == 2
        assert result.content == "First was 2, second was 9."

    def test_max_turns(self):
        """Engine keeps generating code -> hits max_turns."""
        engine = MagicMock()
        engine.engine_id = "mock"
        engine.generate.return_value = _engine_response(
            "More code:\n```python\nprint('hello')\n```"
        )
        agent = NativeOpenHandsAgent(
            engine,
            "test-model",
            tools=[_CodeInterpreterStub()],
            max_turns=3,
        )
        result = agent.run("Keep coding")
        assert result.turns == 3
        assert result.metadata.get("max_turns_exceeded") is True

    def test_event_bus_emissions(self):
        """Verify AGENT_TURN_START and AGENT_TURN_END events."""
        bus = EventBus(record_history=True)
        engine = MagicMock()
        engine.engine_id = "mock"
        engine.generate.return_value = _engine_response("Direct answer.")
        agent = NativeOpenHandsAgent(engine, "test-model", bus=bus)
        agent.run("Hello")
        event_types = [e.event_type for e in bus.history]
        assert EventType.AGENT_TURN_START in event_types
        assert EventType.AGENT_TURN_END in event_types

    def test_event_bus_tool_events(self):
        """Tool execution should trigger TOOL_CALL_START/END events."""
        bus = EventBus(record_history=True)
        engine = MagicMock()
        engine.engine_id = "mock"
        engine.generate.side_effect = [
            _engine_response("Code:\n```python\nprint(1)\n```"),
            _engine_response("Done."),
        ]
        agent = NativeOpenHandsAgent(
            engine,
            "test-model",
            tools=[_CodeInterpreterStub()],
            bus=bus,
        )
        agent.run("Run code")
        event_types = [e.event_type for e in bus.history]
        assert EventType.TOOL_CALL_START in event_types
        assert EventType.TOOL_CALL_END in event_types

    def test_context_passing(self):
        """Pass AgentContext with conversation history."""
        engine = MagicMock()
        engine.engine_id = "mock"
        engine.generate.return_value = _engine_response("Hello!")
        conv = Conversation()
        conv.add(Message(role=Role.USER, content="Previous"))
        conv.add(Message(role=Role.ASSISTANT, content="Previous response"))
        ctx = AgentContext(conversation=conv)
        agent = NativeOpenHandsAgent(engine, "test-model")
        agent.run("Hello", context=ctx)
        call_args = engine.generate.call_args
        messages = call_args[0][0]
        # System prompt + 2 context + user input
        assert len(messages) == 4
        assert messages[0].role == Role.SYSTEM
        assert messages[1].content == "Previous"
        assert messages[3].content == "Hello"

    def test_tool_fallback(self):
        """Non-code tool use via Action: syntax."""
        engine = MagicMock()
        engine.engine_id = "mock"
        engine.generate.side_effect = [
            _engine_response('Action: calculator\nAction Input: {"expression": "7*6"}'),
            _engine_response("The answer is 42."),
        ]
        agent = NativeOpenHandsAgent(
            engine,
            "test-model",
            tools=[_CalculatorStub()],
        )
        result = agent.run("What is 7 times 6?")
        assert result.content == "The answer is 42."
        assert result.turns == 2
        assert len(result.tool_results) == 1
        assert result.tool_results[0].tool_name == "calculator"
        assert result.tool_results[0].content == "42"

    def test_no_code_interpreter_tool(self):
        """Agent has code but no code_interpreter -> tool not found."""
        engine = MagicMock()
        engine.engine_id = "mock"
        engine.generate.side_effect = [
            _engine_response("```python\nprint(1)\n```"),
            _engine_response("Could not run code."),
        ]
        # No tools at all
        agent = NativeOpenHandsAgent(engine, "test-model")
        result = agent.run("Run code")
        assert result.turns == 2
        assert len(result.tool_results) == 1
        assert result.tool_results[0].success is False
        assert "Unknown tool" in result.tool_results[0].content

    def test_no_bus_works(self):
        """Agent runs correctly without an event bus."""
        engine = MagicMock()
        engine.engine_id = "mock"
        engine.generate.return_value = _engine_response("Works!")
        agent = NativeOpenHandsAgent(engine, "test-model")
        result = agent.run("Hello")
        assert result.content == "Works!"

    def test_system_prompt_includes_tool_names(self):
        """System prompt should list available tool names."""
        engine = MagicMock()
        engine.engine_id = "mock"
        engine.generate.return_value = _engine_response("Ok")
        agent = NativeOpenHandsAgent(
            engine,
            "test-model",
            tools=[_CodeInterpreterStub(), _CalculatorStub()],
        )
        agent.run("Hello")
        call_args = engine.generate.call_args
        messages = call_args[0][0]
        system_msg = messages[0]
        assert "code_interpreter" in system_msg.content
        assert "calculator" in system_msg.content

    def test_system_prompt_enriched_descriptions(self):
        """System prompt has enriched descriptions with param schemas."""
        engine = MagicMock()
        engine.engine_id = "mock"
        engine.generate.return_value = _engine_response("Ok")
        agent = NativeOpenHandsAgent(
            engine,
            "test-model",
            tools=[_CodeInterpreterStub(), _CalculatorStub()],
        )
        agent.run("Hello")
        call_args = engine.generate.call_args
        messages = call_args[0][0]
        system_msg = messages[0].content
        assert "### calculator" in system_msg
        assert "### code_interpreter" in system_msg
        assert "expression" in system_msg
        assert "string" in system_msg

    def test_max_turns_content_preserved(self):
        """When max turns exceeded, last content should be preserved."""
        engine = MagicMock()
        engine.engine_id = "mock"
        engine.generate.return_value = _engine_response(
            "Still working:\n```python\nx = 1\n```"
        )
        agent = NativeOpenHandsAgent(
            engine,
            "test-model",
            tools=[_CodeInterpreterStub()],
            max_turns=2,
        )
        result = agent.run("Loop")
        assert result.metadata.get("max_turns_exceeded") is True
        # Should have the last content, not the fallback message
        assert "Still working" in result.content

    def test_observation_appended_to_messages(self):
        """Code output is sent back to the engine as observation."""
        engine = MagicMock()
        engine.engine_id = "mock"
        engine.generate.side_effect = [
            _engine_response("```python\nprint(42)\n```"),
            _engine_response("Got 42."),
        ]
        agent = NativeOpenHandsAgent(
            engine,
            "test-model",
            tools=[_CodeInterpreterStub()],
        )
        agent.run("Print 42")
        second_call = engine.generate.call_args_list[1]
        messages = second_call[0][0]
        last_msg = messages[-1]
        assert last_msg.role == Role.USER
        assert "Output:" in last_msg.content

    def test_event_data_agent_turn_start(self):
        """AGENT_TURN_START event data should include agent id and input."""
        bus = EventBus(record_history=True)
        engine = MagicMock()
        engine.engine_id = "mock"
        engine.generate.return_value = _engine_response("Hi")
        agent = NativeOpenHandsAgent(engine, "test-model", bus=bus)
        agent.run("test input")
        start_events = [
            e for e in bus.history if e.event_type == EventType.AGENT_TURN_START
        ]
        assert len(start_events) == 1
        assert start_events[0].data["agent"] == "native_openhands"
        assert start_events[0].data["input"] == "test input"

    def test_empty_input(self):
        """Agent handles empty input."""
        engine = MagicMock()
        engine.engine_id = "mock"
        engine.generate.return_value = _engine_response("Empty input received.")
        agent = NativeOpenHandsAgent(engine, "test-model")
        result = agent.run("")
        assert result.content == "Empty input received."

    def test_error_400_propagation(self):
        """Engine errors propagate so the eval runner records a real failure.

        Updated from earlier behavior (which swallowed 4xx errors and
        returned a "context too long" placeholder string) — see PR #303
        for the design rationale: silent fakes were scoring 0 without
        surfacing the underlying issue.
        """
        import pytest

        engine = MagicMock()
        engine.engine_id = "mock"
        engine.generate.side_effect = RuntimeError("HTTP 400 Bad Request")
        agent = NativeOpenHandsAgent(engine, "test-model")
        with pytest.raises(RuntimeError, match="HTTP 400"):
            agent.run("Hello")

    def test_xml_tool_call_extraction(self):
        """Agent parses XML-style tool calls."""
        engine = MagicMock()
        engine.engine_id = "mock"
        engine.generate.side_effect = [
            _engine_response("<tool_call>calculator\n$expression=7*6</calculator>"),
            _engine_response("The answer is 42."),
        ]
        agent = NativeOpenHandsAgent(
            engine,
            "test-model",
            tools=[_CalculatorStub()],
        )
        result = agent.run("What is 7 times 6?")
        assert result.content == "The answer is 42."
        assert len(result.tool_results) == 1
        assert result.tool_results[0].content == "42"

    def test_observation_truncation(self):
        """Long tool results are truncated in observations."""
        engine = MagicMock()
        engine.engine_id = "mock"
        engine.generate.side_effect = [
            _engine_response('Action: calculator\nAction Input: {"expression": "1+1"}'),
            _engine_response("Done."),
        ]
        # Make calculator return very long output
        long_calc = _CalculatorStub()
        orig_execute = long_calc.execute

        def _long_execute(**params):
            r = orig_execute(**params)
            return ToolResult(
                tool_name=r.tool_name,
                content="x" * 10000,
                success=True,
            )

        long_calc.execute = _long_execute
        agent = NativeOpenHandsAgent(engine, "test-model", tools=[long_calc])
        agent.run("Compute")
        # Check the observation message sent to the engine
        second_call = engine.generate.call_args_list[1]
        messages = second_call[0][0]
        last_msg = messages[-1]
        assert len(last_msg.content) < 5000
        assert "[Output truncated]" in last_msg.content


# ---------------------------------------------------------------------------
# Truncation tests
# ---------------------------------------------------------------------------


class TestTruncation:
    def test_large_most_recent_assistant_reply_keeps_its_final_question(self):
        agent = NativeOpenHandsAgent(MagicMock(), "test-model")
        current = "Use the second option."
        messages = [
            Message(role=Role.SYSTEM, content="Keep instructions"),
            Message(role=Role.USER, content="Compare the two options."),
            Message(role=Role.ASSISTANT, content="Option details " * 1500 + " Which should I use?"),
            Message(role=Role.USER, content=current),
        ]
        result = agent._truncate_if_needed(messages, max_prompt_tokens=600, protected_user_text=current)
        assert "[Earlier assistant response truncated" in result[2].text
        assert result[2].text.endswith("Which should I use?")
        assert result[3].text == current

    def test_correction_and_current_objective_survive_long_context(self):
        engine = MagicMock()
        engine.engine_id = "mock"
        engine.generate.return_value = _engine_response("Understood")
        agent = NativeOpenHandsAgent(engine, "test-model")
        context = AgentContext()
        context.conversation.add(Message(role=Role.USER, content="Prepare Alpha, but keep its task open."))
        context.conversation.add(Message(role=Role.ASSISTANT, content="Earlier response " * 2000))
        context.conversation.add(Message(role=Role.USER, content="Actually, use Beta instead of Alpha."))
        context.conversation.add(Message(role=Role.ASSISTANT, content="What should I do next?"))
        agent.run("Keep Beta open and summarize the plan.", context=context)
        messages = engine.generate.call_args.args[0]
        assert any("later correction supersedes" in m.text for m in messages if m.role == Role.SYSTEM)
        assert any("Actually, use Beta instead of Alpha." == m.text for m in messages)
        assert messages[-1].text == "Keep Beta open and summarize the plan."
        assert any("Earlier assistant response truncated" in m.text for m in messages)

    def test_old_assistant_prose_is_shortened_without_losing_corrections(self):
        agent = NativeOpenHandsAgent(MagicMock(), "test-model")
        messages = [
            Message(role=Role.SYSTEM, content="Keep instructions"),
            Message(role=Role.USER, content="Original objective"),
            Message(role=Role.ASSISTANT, content="Opening context. " + "Old answer " * 1500 + " Closing decision."),
            Message(role=Role.USER, content="Correction: do not delete the task"),
            Message(role=Role.ASSISTANT, content="Which task do you mean?"),
            Message(role=Role.USER, content="Project Alpha"),
        ]
        result = agent._truncate_if_needed(messages, max_prompt_tokens=600, protected_user_text="Project Alpha")
        assert "[Earlier assistant response truncated" in result[2].text
        assert result[2].text.startswith("Opening context.")
        assert result[2].text.endswith("Closing decision.")
        assert result[3].text == "Correction: do not delete the task"
        assert result[4].text == "Which task do you mean?"
        assert result[5].text == "Project Alpha"

    def test_old_tool_output_is_trimmed_before_user_instructions(self):
        engine = MagicMock()
        engine.engine_id = "mock"
        agent = NativeOpenHandsAgent(engine, "test-model")
        request = "Summarize the article. Do not make any changes."
        original = [
            Message(role=Role.SYSTEM, content="System instructions"),
            Message(role=Role.USER, content=request),
            Message(role=Role.ASSISTANT, content="", tool_calls=[
                ToolCall(id="read-1", name="web_search", arguments="{}"),
            ]),
            Message(role=Role.TOOL, content="old source " * 1200, tool_call_id="read-1"),
        ]

        result = agent._truncate_if_needed(original, max_prompt_tokens=600, protected_user_text=request)

        assert result[0].content == "System instructions"
        assert result[1].content == request
        assert result[2].tool_calls[0].id == result[3].tool_call_id == "read-1"
        assert "[Tool output truncated to fit context window]" in result[3].content
        assert len(result[3].content) < 4000

    def test_agent_preserves_complete_long_request_and_prior_context(self):
        engine = MagicMock()
        engine.engine_id = "mock"
        engine.generate.return_value = _engine_response("Understood")
        agent = NativeOpenHandsAgent(engine, "test-model")
        context = AgentContext()
        context.conversation.add(Message(role=Role.USER, content="Earlier requirement: keep all records."))
        request = "Details about the project. " * 700 + " Do not delete any items."

        agent.run(request, context=context)

        messages = engine.generate.call_args.args[0]
        assert messages[-1].content == request
        assert any("keep all records" in message.text for message in messages)

    def test_short_messages_unchanged(self):
        """Messages under limit are not modified."""
        engine = MagicMock()
        engine.engine_id = "mock"
        agent = NativeOpenHandsAgent(engine, "test-model")
        messages = [
            Message(role=Role.SYSTEM, content="System prompt"),
            Message(role=Role.USER, content="Short query"),
        ]
        result = agent._truncate_if_needed(messages, max_prompt_tokens=1000)
        assert result[1].content == "Short query"

    def test_long_messages_truncated(self):
        """Messages over limit get the last user message truncated."""
        engine = MagicMock()
        engine.engine_id = "mock"
        agent = NativeOpenHandsAgent(engine, "test-model")
        messages = [
            Message(role=Role.SYSTEM, content="System prompt"),
            Message(role=Role.USER, content="x" * 20000),
        ]
        result = agent._truncate_if_needed(messages, max_prompt_tokens=1000)
        assert len(result[1].content) < 20000
        assert "[Input truncated to fit context window]" in result[1].content

    def test_truncation_preserves_system_prompt(self):
        """Truncation only modifies user message, not system prompt."""
        engine = MagicMock()
        engine.engine_id = "mock"
        agent = NativeOpenHandsAgent(engine, "test-model")
        system = "Important system prompt"
        messages = [
            Message(role=Role.SYSTEM, content=system),
            Message(role=Role.USER, content="y" * 20000),
        ]
        result = agent._truncate_if_needed(messages, max_prompt_tokens=1000)
        assert result[0].content == system

    def test_link_request_is_not_truncated_when_it_alone_exceeds_budget(self):
        engine = MagicMock()
        engine.engine_id = "mock"
        agent = NativeOpenHandsAgent(engine, "test-model")
        request = "Important details " * 300 + "Do not delete anything."
        messages = [
            Message(role=Role.SYSTEM, content="System prompt"),
            Message(role=Role.USER, content=request + "\nFetched page text"),
        ]
        result = agent._truncate_if_needed(
            messages, max_prompt_tokens=100, protected_user_text=request,
        )
        assert result[-1].content.startswith(request)
        assert "Do not delete anything." in result[-1].content
        assert "[Fetched content truncated to fit context window]" in result[-1].content


# ---------------------------------------------------------------------------
# URL expansion tests
# ---------------------------------------------------------------------------


class TestUrlExpansion:
    def test_url_is_not_fetched_without_web_search_tool(self, monkeypatch):
        from friday.security.runtime import execute_secured_tool

        fetch = MagicMock(wraps=execute_secured_tool)
        monkeypatch.setattr("friday.security.runtime.execute_secured_tool", fetch)
        agent = NativeOpenHandsAgent(MagicMock(), "test-model", tools=[])
        text, expanded = agent._expand_urls("Read https://example.com/article")
        assert text == "Read https://example.com/article"
        assert expanded is False
        fetch.assert_not_called()

    def test_no_url_returns_false(self):
        agent = NativeOpenHandsAgent(MagicMock(), "test-model")
        text, expanded = agent._expand_urls("What is 2+2?")
        assert text == "What is 2+2?"
        assert expanded is False

    def test_url_detected_returns_true(self, monkeypatch):
        import httpx
        from friday.tools.web_search import WebSearchTool

        mock_resp = MagicMock()
        mock_resp.text = "<html><body>Page content</body></html>"
        mock_resp.headers = {"content-type": "text/html"}
        mock_resp.raise_for_status = MagicMock()
        monkeypatch.setattr(httpx.Client, "get", MagicMock(return_value=mock_resp))

        agent = NativeOpenHandsAgent(MagicMock(), "test-model", tools=[WebSearchTool()])
        text, expanded = agent._expand_urls("Summarize: https://example.com/article")
        assert expanded is True
        assert "Page content" in text
        assert "Content from" in text

    def test_link_fetch_keeps_following_instructions_when_context_is_long(self, monkeypatch):
        from friday.tools.web_search import WebSearchTool

        monkeypatch.setattr(
            WebSearchTool, "execute",
            lambda *args, **kwargs: ToolResult(tool_name="web_search", content="source " * 900),
        )

        engine = MagicMock()
        engine.engine_id = "mock"
        engine.generate.return_value = _engine_response("Summary")
        agent = NativeOpenHandsAgent(engine, "test-model", tools=[WebSearchTool()])
        context = AgentContext()
        context.conversation.add(Message(role=Role.USER, content="Earlier context " * 450))
        request = (
            "Read https://example.com/article and summarize it. " + "detail " * 500
            + " Do not recommend paid services."
        )

        agent.run(request, context=context)

        sent = engine.generate.call_args.args[0]
        assert any(message.role == Role.USER and message.content == request for message in sent)
        assert any("Earlier context" in message.text for message in sent)
        assert sent[-1].role == Role.TOOL
        assert "[Tool output truncated to fit context window]" in sent[-1].content

    def test_url_expansion_failure_returns_false(self, monkeypatch):
        import httpx
        from friday.tools.web_search import WebSearchTool

        monkeypatch.setattr(
            httpx.Client,
            "get",
            MagicMock(side_effect=Exception("Connection error")),
        )
        agent = NativeOpenHandsAgent(MagicMock(), "test-model", tools=[WebSearchTool()])
        text, expanded = agent._expand_urls("Read https://example.com/broken")
        assert expanded is False

    def test_url_prefetch_uses_network_policy_rate_and_runtime_identity(
        self, monkeypatch
    ):
        import httpx

        from friday.core.events import EventBus, EventType
        from friday.security.capabilities import CapabilityPolicy
        from friday.tools.web_search import WebSearchTool

        class _RecordingLimiter:
            def __init__(self):
                self.keys = []

            def check(self, key):
                self.keys.append(key)
                return True, 0.0

        fetch = MagicMock()
        monkeypatch.setattr(httpx.Client, "get", fetch)
        policy = CapabilityPolicy(default_deny=True)
        policy.grant("_default", "network:fetch")
        policy.deny("restricted-native", "network:fetch")
        limiter = _RecordingLimiter()
        bus = EventBus(record_history=True)
        agent = NativeOpenHandsAgent(
            MagicMock(),
            "test-model",
            tools=[WebSearchTool()],
            bus=bus,
            capability_policy=policy,
            rate_limiter=limiter,
            agent_id="restricted-native",
        )

        text, expanded = agent._expand_urls("Read https://example.com/private")

        assert text == "Read https://example.com/private"
        assert expanded is False
        fetch.assert_not_called()
        assert limiter.keys == ["restricted-native:web_search"]
        assert any(
            event.event_type == EventType.CAPABILITY_DENIED
            and event.data["agent_id"] == "restricted-native"
            and event.data["capability"] == "network:fetch"
            for event in bus.history
        )

    def test_url_prefetch_keeps_tools_available_for_followup(self, monkeypatch, tmp_path):
        """A link fetch must not prevent the requested next action."""
        import json
        from friday.tools.web_search import WebSearchTool
        from friday.tools.item_tools import ItemStoreTool
        from friday.tools.item_store import ItemStore

        monkeypatch.setattr(WebSearchTool, "execute", lambda *a, **kw: ToolResult(
            tool_name="web_search", content="The registration deadline is January 30."
        ))

        engine = MagicMock()
        engine.engine_id = "mock"
        engine.generate.side_effect = [
            {"content": "", "tool_calls": [{"id": "save", "name": "item_store",
                "arguments": json.dumps({"action": "add", "title": "Register", "item_type": "task"})}], "usage": {}},
            _engine_response("Saved the registration task."),
        ]
        path = str(tmp_path / "items.db")
        agent = NativeOpenHandsAgent(engine, "test-model", tools=[WebSearchTool(), ItemStoreTool(path)])
        result = agent.run("Read https://example.com/article and create a task called Register.")
        with ItemStore(path) as store:
            assert [item.title for item in store.list_items()] == ["Register"]
        assert [item.tool_name for item in result.tool_results] == ["web_search", "item_store"]
        messages = engine.generate.call_args_list[0].args[0]
        assert any(message.role == Role.TOOL and "deadline" in message.text for message in messages)
        assert any(message.role == Role.USER and "create a task" in message.text for message in messages)
