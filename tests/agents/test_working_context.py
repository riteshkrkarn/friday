from unittest.mock import MagicMock

from openjarvis.agents._stubs import AgentContext
from openjarvis.agents.native_openhands import NativeOpenHandsAgent
from openjarvis.agents.working_context import WorkingContext
from openjarvis.core.types import Message, Role, ToolResult
from openjarvis.tools.web_search import WebSearchTool


def test_goal_correction_and_open_question_survive_compression_and_link(monkeypatch):
    context = AgentContext()
    for role, body in [
        (Role.SYSTEM, "Private setup"),
        (Role.USER, "Hello"),
        (Role.USER, "Compare the travel grants"),
        (Role.USER, "Actually only include free events."),
        (Role.ASSISTANT, "a" * 12000 + "\nGrant abcdef123456. Which city?\n" + "b" * 12000),
    ]:
        context.conversation.add(Message(role=role, content=body))
    engine = MagicMock()
    engine.generate.return_value = {"content": "One grant.", "usage": {}}
    monkeypatch.setattr(WebSearchTool, "execute", lambda *a, **kw: ToolResult("web_search", "source data"))
    agent = NativeOpenHandsAgent(engine, "test-model", tools=[WebSearchTool()])
    agent.run("Bangalore. Check https://example.org for dates.", context)
    state = context.metadata["working_context"]
    assert state.objective == 2 and state.constraints == (3,)
    assert state.question == "Which city?" and state.candidates == ("abcdef123456",)
    sent = engine.generate.call_args.args[0]
    assert sent[-1].role == Role.TOOL
    assert "goal in turn 2" in sent[0].text
    assert "abcdef123456" not in sent[0].text
    answer = next(m.text for m in sent if m.role == Role.ASSISTANT and not m.tool_calls)
    assert "Which city?" in answer and "abcdef123456" in answer
    assert "truncated" in answer and len(answer) < 3000 * 4
    assert any("only include free events" in m.text for m in sent)
    agent.run("hello")
    assert all("abcdef123456" not in m.text for m in engine.generate.call_args.args[0])


def test_new_topic_and_user_reply_retire_old_references():
    turns = [Message(role=Role.USER, content="Only consider abcdef123456"),
             Message(role=Role.ASSISTANT, content="Which day?"),
             Message(role=Role.USER, content="New topic. Compare internships.")]
    state = WorkingContext.from_turns(turns)
    assert state.objective == 3
    assert not state.constraints and not state.candidates and not state.question
