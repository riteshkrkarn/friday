from friday.core.types import Message, Role, ToolCall
from friday.engine.context_budget import count, plan

MODEL = "groq/openai/gpt-oss-120b"
TOOLS = [{"type": "function", "function": {"name": "read", "description": "d" * 500}}]


def test_planning_counts_wire_fields_and_unicode():
    short = [Message(Role.USER, "a" * 100)]
    assert count(MODEL, short, TOOLS) > count(MODEL, short)
    assert count(MODEL, [Message(Role.USER, "\u0915" * 100)]) > count(MODEL, short)
    assert count("nvidia/test", short) > count(MODEL, short)
    call = ToolCall("read1", "read", '{"key":"' + "x" * 1200 + '"}')
    assert count(MODEL, [Message(Role.ASSISTANT, "", tool_calls=[call])]) > 300


def test_plan_distinguishes_window_throughput_and_output():
    full = plan(MODEL, 2048, TOOLS, remaining=8000, window=32000)
    assert full.hard == 8000 - 2048 - full.schema
    assert full.target == full.hard - 512
    assert plan(MODEL, 2048, remaining=8000, window=4000).hard == 1952
    assert plan(MODEL, 2048, remaining=2000).target == 0
    assert plan(MODEL, 4096).target < plan(MODEL, 1024).target
    assert plan("custom", 1024).hard is None
