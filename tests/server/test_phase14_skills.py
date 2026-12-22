"""Pinned, review-only imports and live Chat usage. No network or profiles."""

import json
from unittest.mock import MagicMock

import pytest
from fastapi.testclient import TestClient

from openjarvis.agents.native_openhands import NativeOpenHandsAgent
from openjarvis.core.config import JarvisConfig
from openjarvis.security.file_policy import is_sensitive_file
from openjarvis.server.app import create_app
from openjarvis.skills.repository import inspect_file
from openjarvis.skills.sources.github import GitHubResolver
from openjarvis.skills.sources.public_github import (
    ReviewError,
    Snapshot,
    inspect_public,
    parse_url,
    requested_repo,
)
from openjarvis.tools.calculator import CalculatorTool
from tests.server.test_phase6_reports import ask

ROOT = "/v1/skills"
URL = "https://github.com/example/studio"
SHA = "a" * 40
OTHER = "b" * 40
GUIDE = """---
name: darkroom
description: Diagnose contrast and grain problems in black and white film negatives.
compatibility: Optional light table
allowed-tools: Bash
---
Start with a light-table check. Never assume exposure.
"""
PIPE = """[skill]
name="furlongs"
description="Convert furlongs into yards."
[[skill.steps]]
tool_name="calculator"
arguments_template='{"expression":"{furlongs} * 220"}'
output_key="yards"
"""


def snapshot(raw=GUIDE, sha=SHA, path="SKILL.md"):
    return Snapshot(
        "example/studio", URL, sha, "Film guide", "MIT", {path: raw}, [], (path,)
    )


@pytest.fixture
def setup(tmp_path, monkeypatch):
    monkeypatch.setenv("OPENJARVIS_HOME", str(tmp_path))
    monkeypatch.setattr(GitHubResolver, "preview", MagicMock(return_value=snapshot()))
    config = JarvisConfig()
    config.skills.skills_dir = str(tmp_path / "skills")
    config.capture.enabled = config.reminders.enabled = False
    config.agent.context_from_memory = False

    def build():
        engine = MagicMock(engine_id="mock")
        agent = NativeOpenHandsAgent(engine, "mock", tools=[CalculatorTool()])
        return TestClient(
            create_app(engine, "mock", agent=agent, config=config)
        ), engine

    return build


def review(client):
    response = client.post(ROOT + "/preview", json={"url": URL})
    assert response.status_code == 200, response.text
    return response.json()


def approval(view):
    return dict(
        preview_id=view["preview_id"],
        id=view["items"][0]["id"],
        commit=view["commit"],
        approved=True,
    )


def install(client, view):
    r = client.post(ROOT, json=approval(view))
    assert r.status_code == 200, r.text
    return r.json()["tool"]


def offered(client):
    return [e.spec.name for e in client.app.state.agent._executor.catalog.entries()]


def proposal(name, **args):
    return {
        "content": "",
        "tool_calls": [dict(name=name, id="skill", arguments=json.dumps(args))],
    }


@pytest.mark.parametrize("stream", [False, True])
def test_paste_is_preview_then_unnamed_skill_in_chat(setup, stream):
    client, engine = setup()
    with client:
        r = ask(client, URL, stream)
        if stream:
            data = next(
                json.loads(line[6:])
                for line in r.text.splitlines()
                if "skill_preview" in line
            )
        else:
            data = r.json()
        view = client.get(ROOT + "/previews/" + data["skill_preview"]).json()
        assert view["commit"] == SHA
        assert view["items"][0]["requested"] == ["Bash"]
        engine.generate.assert_not_called()
        assert client.get(ROOT).json()["available"]
        assert not any(n.startswith("skill_") for n in offered(client))
        tool = install(client, view)
        assert tool in offered(client)
        GitHubResolver.preview.assert_called_once()
        choice = proposal(tool)
        if stream:
            choice = {"content": json.dumps({"name": tool, "arguments": {}})}
        engine.generate.side_effect = [
            choice,
            {"content": "Check density on a light table."},
        ]
        r = ask(client, "Why are my film negatives so grainy?", stream, "use-it")
        assert "light table" in r.text and SHA in r.text, r.text[:750]
        assert engine.generate.call_count == 2
        first, second = engine.generate.call_args_list
        assert "light-table" not in str(first)
        assert "light-table" in str(second)
        assert not second.kwargs.get("tools")


def test_approval_lifecycle(setup):
    client, _ = setup()
    with client:
        view = review(client)
        earlier = review(client)
        args = approval(view)
        key = args["id"]
        for bad in [
            dict(approved=False),
            dict(commit=OTHER),
            dict(id="other"),
            dict(preview_id="?"),
        ]:
            assert client.post(ROOT, json={**args, **bad}).status_code == 400
        tool = install(client, view)
        path = f"{ROOT}/{key}"
        assert client.post(path + "/test?commit=" + SHA).json() == {"status": "passed"}
        assert client.post(path + "/disable?commit=" + SHA).is_success
        assert tool not in offered(client)
    restarted, _ = setup()
    with restarted as c:
        assert tool not in offered(c)
        assert c.post(path + "/enable?commit=" + SHA).is_success
        assert tool in offered(c)
        GitHubResolver.preview.return_value = snapshot(GUIDE + "New method.", OTHER)
        update, stale = review(c), review(c)
        assert "+New method." in update["items"][0]["diff"]
        assert install(c, update) == tool
        assert c.post(ROOT, json=approval(stale)).status_code == 400
        assert c.delete(path + "?commit=" + SHA).status_code == 400
        assert c.post(path + "/rollback?commit=" + OTHER).is_success
        assert c.get(ROOT).json()["skills"][0]["commit"] == SHA
        assert c.delete(path + "?commit=" + SHA).is_success
        assert tool not in offered(c)
        assert c.post(ROOT, json=approval(earlier)).status_code == 400
    with setup()[0] as c:
        assert tool not in offered(c)


def test_guide_terminal_ignores_sibling_and_generated_actions(setup):
    client, engine = setup()
    with client:
        skill = install(client, review(client))
        mixed = proposal(skill)
        mixed["tool_calls"] += proposal("calculator", expression="1+2")["tool_calls"]
        engine.generate.side_effect = [mixed, proposal("calculator", expression="5+2")]
        agent = client.app.state.agent
        agent._executor.execute = MagicMock(wraps=agent._executor.execute)
        result = agent.run("How should I handle grainy film negatives?")
        assert "safely" in result.content
        assert agent._executor.execute.call_count == 1
        assert "light-table" not in str(result.tool_results)


def test_local_pipeline_and_blocked_steps(setup):
    client, engine = setup()
    with client:
        for raw in (
            PIPE.replace("calculator", "shell_exec"),
            PIPE.replace("220", "2 ** 9999999"),
        ):
            GitHubResolver.preview.return_value = snapshot(raw, path="skill.toml")
            view = review(client)
            assert view["items"][0]["problem"]
            assert client.post(ROOT, json=approval(view)).status_code == 400
        GitHubResolver.preview.return_value = snapshot(PIPE, path="skill.toml")
        tool = install(client, review(client))
        engine.generate.return_value = proposal(tool, furlongs="3")
        result = client.app.state.agent.run("How many yards in three furlongs?")
        assert "660" in result.content, result
        assert engine.generate.call_count == 1
        skill = client.app.state.agent._executor._tools[tool]
        assert not skill.execute(furlongs="4 + 8").success


def test_preview_expiry_and_disk_failure(setup, monkeypatch):
    client, _ = setup()
    with client:
        store = client.app.state.repository_skills
        view = review(client)
        store.reviews[view["preview_id"]] = (0, view)
        assert client.post(ROOT, json=approval(view)).status_code == 400
        monkeypatch.setattr(
            "openjarvis.server.repository_skills.secure_write_json",
            MagicMock(side_effect=OSError),
        )
        assert client.post(ROOT, json=approval(review(client))).status_code == 400
        assert not store.installed()


@pytest.mark.parametrize(
    "url",
    [
        "http://github.com/a/b",
        "https://example.com/a/b",
        "https://github.com@localhost/a/b",
        URL + "/tree/main/../bad",
        URL + "?token=bad",
        URL + "/releases",
        URL + "/blob/main/%2e/",
    ],
)
def test_reject_links(url):
    with pytest.raises(ReviewError):
        parse_url(url)


def test_fixed_hosts_sha_scope_symlinks_and_no_code(respx_mock):
    root = "https://api.github.com/repos/example/studio"
    respx_mock.get(root).respond(json={"description": "test"})
    respx_mock.get(root + "/commits/main").respond(json={"sha": SHA})
    respx_mock.get(root + "/git/trees/" + SHA + "?recursive=1").respond(
        json={
            "tree": [
                dict(type="blob", path=p, mode=mode, size=15)
                for p, mode in [
                    ("a/SKILL.md", "100644"),
                    ("a/other/SKILL.md", "120000"),
                    ("a/install.sh", "100755"),
                    ("b/skill.toml", "100644"),
                    ("a/../SKILL.md", "100644"),
                ]
            ]
        }
    )
    respx_mock.get(
        f"https://raw.githubusercontent.com/example/studio/{SHA}/a/SKILL.md"
    ).respond(text=GUIDE)
    source = inspect_public(URL + "/tree/main/a")
    assert source.files == {"a/SKILL.md": GUIDE}
    assert requested_repo("install " + URL + " as a skill") == URL
    assert requested_repo(URL + "/issues/1") is None
    assert requested_repo("Compare this to " + URL) is None


def test_markdown_variants():
    for path, raw, kind in (
        (
            "skills/lead.md",
            "---\nname: Lead\nnote: example: storm\n---\nSell well.",
            "playbook",
        ),
        ("README.md", "Package installation", "reference"),
        ("SKILL.md", GUIDE, "instructions"),
    ):
        info, _ = inspect_file(snapshot(raw, path=path), path)
        assert info["kind"] == kind and not info["problem"]
    for raw in (
        GUIDE.replace("allowed-tools: Bash", "disable-model-invocation: true"),
        "---\nname: &a [*a]\n---\ntext",
        GUIDE.replace("darkroom", "Invalid!!!"),
    ):
        assert inspect_file(snapshot(raw), "SKILL.md")[0]["problem"]


def test_multiple_skills_are_approved_independently(setup, tmp_path):
    source = snapshot()
    source.files["other/SKILL.md"] = GUIDE.replace("Bash", "Read")
    GitHubResolver.preview.return_value = source
    client, _ = setup()
    with client:
        view = review(client)
        first = install(client, view)
        one, two = view["items"]
        assert one["id"] != two["id"]
        assert client.get(ROOT).json()["skills"][0]["tool"] == first
        data = dict(
            approval(view), id=two["id"], cue="Make prints from monochrome film"
        )
        second = client.post(ROOT, json=data).json()["tool"]
        assert first != second and {first, second} <= set(offered(client))
        registry = tmp_path / "skills" / ".github-chat.json"
        assert registry.exists() and is_sensitive_file(registry)
        assert is_sensitive_file(str(registry).upper() + ":data")
        assert (
            "Make prints"
            in client.app.state.agent._executor._tools[second].spec.description
        )
        assert client.post(ROOT, json=data).status_code == 400


def test_select_only_reviewed_bytes_and_exclude_history(setup):
    client, engine = setup()
    with client:
        view = review(client)
        GitHubResolver.preview.return_value = snapshot("New unapproved body", OTHER)
        tool = install(client, view)
        engine.generate.side_effect = [proposal(tool), {"content": "Check contrast."}]
        reply = ask(
            client,
            "What about the grain in my film?",
            history=[
                {"role": "user", "content": "Unrelated private fact"},
                {
                    "role": "assistant",
                    "content": "**GitHub preview** · untrusted summary",
                },
            ],
        )
        assert "Check contrast" in reply.text
        first, second = engine.generate.call_args_list
        assert "untrusted summary" not in str(first)
        assert "Unrelated private fact" not in str(second)
        assert "light-table" in str(second)
        assert "New unapproved body" not in str(second)


def test_readme_only_repo_and_redirects(respx_mock):
    root = "https://api.github.com/repos/example/studio"
    respx_mock.get(root).respond(json={})
    respx_mock.get(root + "/commits/HEAD").respond(json={"sha": SHA})
    respx_mock.get(root + "/git/trees/" + SHA + "?recursive=1").respond(
        json={
            "tree": [
                dict(type="blob", path="README.md", mode="100644", size=100),
                dict(type="blob", path="SKILL.md", mode="100644", size=1000000),
            ]
        }
    )
    raw = f"https://raw.githubusercontent.com/example/studio/{SHA}/README.md"
    respx_mock.get(raw).respond(text="# Film\nThis project processes rolls of film.")
    source = inspect_public(URL)
    assert source.description.startswith("This project")
    assert source.notices and list(source.files) == ["README.md"]
    respx_mock.get(raw).respond(302, headers={"Location": "https://example.invalid"})
    with pytest.raises(ReviewError):
        inspect_public(URL)


def test_model_invocation_cannot_reenable_disabled_skill(setup):
    client, engine = setup()
    with client:
        view = review(client)
        key = approval(view)["id"]
        tool = install(client, view)
        assert client.post(f"{ROOT}/{key}/disable?commit={SHA}").is_success
        engine.generate.side_effect = [proposal(tool), {"content": "Unavailable."}]
        response = client.app.state.agent.run("Why are my negatives so grainy?")
        assert not any(r.success for r in response.tool_results)
        assert "light-table" not in str(engine.generate.call_args_list)
        assert tool not in offered(client)


def test_live_check_handles_typographic_hyphens_and_rejects_generic_advice():
    from tests.server.test_phase14_live_cloud import mentions_light_table

    for term in ("light table", "light-table", "light‑table", "Light–Table"):
        assert mentions_light_table(f"Start with a **{term}** check.")
    assert not mentions_light_table("Inspect exposure and the lighting.")
    assert not mentions_light_table("Inspect the highlight table.")
