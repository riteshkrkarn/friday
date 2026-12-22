"""Three optional requests per provider. Only synthetic skill text and questions."""

import os
import re
from unittest.mock import MagicMock

import httpx
import pytest

from openjarvis.agents import native_openhands
from openjarvis.engine.cloud import CloudEngine
from openjarvis.engine.nim import NIMEngine
from openjarvis.server.repository_skills import RepositorySkills
from openjarvis.skills.sources.github import GitHubResolver
from openjarvis.tools import description_loader
from openjarvis.tools.calculator import CalculatorTool
from openjarvis.tools.think import ThinkTool
from tests.server.test_phase14_skills import SHA, URL, snapshot

pytestmark = pytest.mark.skipif(
    os.getenv("FRIDAY_RUN_CLOUD_TESTS") != "1", reason="consumes provider quota"
)


def mentions_light_table(text):
    """Accept spacing and typographic hyphens without relaxing the equipment check."""
    return bool(re.search(r"\blight[\s‐‑‒–—-]+table\b", text, re.I))


@pytest.mark.parametrize("related", [True, False], ids=["apply", "unrelated"])
def test_live_github_guide(related, tmp_path, monkeypatch):
    model = os.getenv("FRIDAY_TEST_MODEL", "groq/openai/gpt-oss-120b")
    groq = model.startswith("groq/")
    assert groq or model.startswith("nvidia/")
    assert os.getenv("GROQ_API_KEY" if groq else "NIM_API_KEY")
    monkeypatch.setenv("OPENJARVIS_HOME", str(tmp_path))
    monkeypatch.setattr(native_openhands, "load_system_prompt_override", lambda _: None)
    monkeypatch.setattr(native_openhands, "load_few_shot_exemplars", lambda _: [])
    monkeypatch.setattr(description_loader, "_cache", {})
    monkeypatch.setattr(GitHubResolver, "preview", MagicMock(return_value=snapshot()))
    host = "api.groq.com" if groq else "integrate.api.nvidia.com"
    sent = []
    send = httpx.Client._send_single_request
    limit = 2 if related else 1

    def bounded(client, request):
        if (
            len(sent) >= limit
            or request.url.host != host
            or not request.url.path.endswith("/chat/completions")
        ):
            pytest.fail("Unexpected provider request blocked")
        sent.append(True)
        return send(client, request)

    monkeypatch.setattr(httpx.Client, "_send_single_request", bounded)
    engine = CloudEngine() if groq else NIMEngine(host="https://" + host)
    try:
        agent = native_openhands.NativeOpenHandsAgent(
            engine,
            model,
            max_turns=1,
            temperature=0,
            max_tokens=768,
            tools=[CalculatorTool(), ThinkTool()],
        )
        store = RepositorySkills(agent, tmp_path / "skills")
        review = store.preview(URL)
        item = review["items"][0]
        tool = store.install(review["preview_id"], item["id"], SHA, None)["tool"]
        if related:
            result = agent.run(
                "My black and white negatives look flat and unusually grainy. "
                "Use the relevant guidance you have. What should I check first?"
            )
            assert [t.tool_name for t in result.tool_results] == [tool], model
            assert mentions_light_table(result.content), f"{model}\n{result.content}"
            assert SHA in result.content
        else:
            result = agent.run("What is the capital of Italy? One word please.")
            assert tool not in [t.tool_name for t in result.tool_results], model
            assert "rome" in result.content.lower(), f"{model}\n{result.content}"
        assert len(sent) == limit
    finally:
        engine.close()
