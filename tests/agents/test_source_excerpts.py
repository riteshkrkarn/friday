from unittest.mock import MagicMock, patch

import pytest

from friday.agents.native_openhands import NativeOpenHandsAgent, _SourceExcerptTool
from friday.core.types import Role, ToolResult
from friday.tools.web_search import WebSearchTool


def test_source_reader_recovers_omitted_text_without_another_fetch():
    page = "\n".join(f"Paragraph {i} on an unrelated topic." for i in range(600))
    page += "\nEligibility: India. Deadline 15 May."
    prompts = []

    def capture(messages, **kwargs):
        prompts.append(messages)
        if len(prompts) == 1:
            return {
                "content": "",
                "tool_calls": [
                    {
                        "id": "look",
                        "name": "source_excerpt",
                        "arguments": '{"source":1,"query":"Paragraph 123 "}',
                    }
                ],
            }
        return {"content": "Done."}

    engine = MagicMock(engine_id="mock", supports_native_tools=True)
    engine.generate.side_effect = capture
    agent = NativeOpenHandsAgent(
        engine, "groq/openai/gpt-oss-120b", tools=[WebSearchTool()]
    )
    with patch.object(
        WebSearchTool, "execute", return_value=ToolResult("web_search", page)
    ) as fetch:
        result = agent.run(
            "Read https://example.com/event for eligibility and deadline."
        )
    assert fetch.call_count == 1
    assert result.tool_results[0].content == page
    assert "source_excerpt" in prompts[0][-1].text
    assert "Eligibility: India" in prompts[0][-1].text
    assert "Paragraph 123 " not in prompts[0][-1].text
    assert prompts[1][-1].role == Role.TOOL
    assert prompts[1][-1].tool_call_id == "look"
    assert "Paragraph 123 " in prompts[1][-1].text
    assert "source_excerpt" not in agent._executor._tools


@pytest.mark.parametrize("bad", [0, -1, True, 2, "1"])
def test_reader_rejects_ambiguous_indexes_and_revoked_tools(bad):
    tool = WebSearchTool()
    agent = NativeOpenHandsAgent(MagicMock(), "mock", tools=[tool])
    reader = _SourceExcerptTool(agent._executor.catalog)
    reader.sources[1] = (tool, "A" * 5000)
    assert not reader.execute(source=bad).success
    assert len(reader.execute(source=1).content) < 1700
    agent._executor.catalog.set_enabled("web_search", False)
    assert not reader.execute(source=1).success
