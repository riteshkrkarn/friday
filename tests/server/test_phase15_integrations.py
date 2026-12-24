"""Native Chat, explicit grants and the host/isolated worker boundary."""

import io
import json
import subprocess
import zipfile
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest
from fastapi.testclient import TestClient

from friday.agents.native_openhands import NativeOpenHandsAgent
from friday.core.config import JarvisConfig
from friday.core.types import ToolCall
from friday.engine.nim import NIMEngine
from friday.security.file_policy import is_sensitive_file
from friday.server.app import create_app
from friday.skills import isolated
from friday.skills.approved_sources import (
    GITHUB,
    LEARN,
    NO_CAPTIONS,
    SELLBIRD,
    YOUTUBE,
    public_payload,
    target,
)
from friday.skills.integrations import APPS, selected_link
from friday.skills.sources.public_github import ReviewError
from friday.tools.calculator import CalculatorTool
from friday.tools.catalog import chat_scope
from friday.tools.item_tools import ItemStoreTool
from friday.tools.web_search import WebSearchTool
from tests.server.test_phase6_reports import ask
from tests.server.test_phase14_skills import ROOT, offered, proposal

IMAGE = "sha256:" + "a" * 64
URL = "https://github.com/example/studio/issues/12"
WATCH = "https://www.youtube.com/watch?v=abcdefghijk"
STUDY = dict(
    title="Fourier series",
    pending="exercise",
    kind="practice",
    updated_at="2026-11-12T10:00:00Z",
)
SELL_COUNTS = {"Emails": 1, "Conversations": 1, "Leads": 1, "Posts and texts": 0}


@pytest.fixture
def setup(tmp_path, monkeypatch):
    monkeypatch.setenv("OPENJARVIS_HOME", str(tmp_path))
    config = JarvisConfig()
    config.skills.skills_dir = str(tmp_path / "skills")
    config.capture.enabled = config.reminders.enabled = False
    config.agent.context_from_memory = False
    config.server.planning_interpreter = True

    def build():
        engine = MagicMock(engine_id="mock")
        web = WebSearchTool()
        web.execute = MagicMock(
            side_effect=AssertionError("Unexpected generic web read")
        )
        agent = NativeOpenHandsAgent(
            engine,
            "mock",
            tools=[CalculatorTool(), web, ItemStoreTool(str(tmp_path / "today.db"))],
        )
        app = create_app(engine, "mock", agent=agent, config=config)
        return TestClient(app), engine

    return build


def access(c, key, approved=True, **params):
    return c.post(
        ROOT + "/integrations/" + key,
        json=dict(approved=approved, grants=APPS[key][3], **params),
    )


@pytest.fixture
def runtime(monkeypatch):
    monkeypatch.setattr(isolated, "local_image", lambda: IMAGE)
    mock = MagicMock(
        side_effect=lambda image, payload, check: (
            SELL_COUNTS
            if payload["kind"] == "sellbird"
            else dict(title="demo", text="Friday verification")
        )
    )
    monkeypatch.setattr(isolated, "run", mock)
    return mock


@pytest.mark.parametrize("stream", [True, False])
def test_plugin_and_study_are_explicit_local_reads(setup, stream):
    client, engine = setup()
    with client as c:
        archive = c.get(ROOT + "/companion/learnharness")
        with zipfile.ZipFile(io.BytesIO(archive.content)) as z:
            assert len(z.namelist()) == 3
            assert b"listSessions" in z.read("friday-export/dist/backend.cjs")
        assert not set(APPS) & set(offered(c))
        assert (
            access(c, LEARN, sessions=[dict(STUDY, messages=["hidden"])]).status_code
            == 422
        )
        assert access(c, LEARN, sessions=[]).status_code == 400
        assert access(
            c, LEARN, sessions=[STUDY, dict(STUDY, pending="none", title="Geometry")]
        ).is_success
        assert LEARN in offered(c)
        engine.generate.return_value = proposal(LEARN)
        response = ask(
            c, "Which exercise should I come back to in my next study session?", stream
        )
        assert "Fourier series" in response.text and "Geometry" not in response.text
        assert "Fourier series" not in str(engine.generate.call_args_list)
        assert engine.generate.call_count == 1
        agent = c.app.state.agent
        with chat_scope(agent._executor.catalog):
            assert not agent._executor.execute(ToolCall("nested", LEARN, "{}")).success
        assert access(c, LEARN, False).is_success and LEARN not in offered(c)
        engine.generate.return_value = {"content": "Check the selection."}
        ask(
            c,
            "How about tomorrow?",
            False,
            "again",
            history=[
                {"role": "assistant", "content": "**Tool result** · Fourier series"}
            ],
        )
        assert "Fourier series" not in str(engine.generate.call_args_list)
    with setup()[0] as c:
        assert LEARN not in offered(c)


@pytest.mark.parametrize("stream", [False, True])
def test_unambiguous_study_lookup_never_calls_a_model(setup, stream):
    client, engine = setup()
    with client as c:
        access(c, LEARN, sessions=[STUDY]).raise_for_status()
        question = (
            "Which practice exercise did I leave unfinished in my study sessions?"
        )
        answer = ask(c, question, stream, request_id="local-study")
        assert "Fourier series" in answer.text
        assert "Retry the unfinished exercise" in answer.text
        if not stream:
            assert answer.json()["usage"]["total_tokens"] == 0
        engine.generate.assert_not_called()
        access(c, LEARN, False).raise_for_status()
        engine.generate.return_value = {"content": "No study access."}
        answer = ask(c, question, stream, request_id="revoked-study")
        assert "Fourier series" not in answer.text
        engine.generate.assert_called_once()


@pytest.mark.parametrize("pending", ["question", "exercise"])
def test_specific_study_lookup_with_competing_records_stays_model_assisted(
    setup, pending
):
    client, engine = setup()
    with client as c:
        other = dict(STUDY, title="Geometry", pending=pending)
        access(c, LEARN, sessions=[STUDY, other]).raise_for_status()
        engine.generate.return_value = {"content": "Which session?"}
        reply = ask(c, "Which exercise is unfinished in my practice sessions?")
        assert "Which session?" in reply.text
        engine.generate.assert_called_once()
        assert "Fourier series" not in str(engine.generate.call_args)


@pytest.mark.parametrize("stream", [False, True])
def test_nim_study_read_keeps_the_selection_local(setup, respx_mock, stream):
    client, engine = setup()
    nim = NIMEngine(host="https://nim.test")
    engine.generate.side_effect = nim.generate
    route = respx_mock.post("https://nim.test/v1/chat/completions")
    question = "Which practice exercise did I leave unfinished in my study sessions?"
    try:
        with client as c:
            access(c, LEARN, sessions=[STUDY]).raise_for_status()
            for i, (args, valid) in enumerate(
                [("{}", True), (None, True), ('{"query":"practice"}', False)]
            ):
                call = {
                    "type": "function",
                    "id": "study",
                    "function": {"name": LEARN, "arguments": args},
                }
                choice = {
                    "finish_reason": "tool_calls",
                    "message": {"tool_calls": [call]},
                }
                route.respond(json={"choices": [choice]})
                # Exercise NIM's adapter on a follow-up. A standalone study
                # lookup now uses the selected sessions without a model call.
                response = ask(
                    c,
                    question,
                    stream,
                    request_id=f"study-{i}",
                    history=[{"role": "user", "content": "Use my study sessions."}],
                )
                assert route.call_count == i + 1
                body = route.calls[-1].request.content
                assert b"Fourier series" not in body
                study = next(
                    t["function"]
                    for t in json.loads(body)["tools"]
                    if t["function"]["name"] == LEARN
                )
                assert study["parameters"]["properties"] == {}
                assert study["parameters"]["additionalProperties"] is False
                description = study["description"].lower()
                assert "{}" in description
                assert "query" not in description and "url" not in description
                if valid:
                    assert "Fourier series" in response.text
                    assert "Retry the unfinished exercise" in response.text
                else:
                    assert "Nothing ran" in response.text
                    assert "Fourier series" not in response.text
    finally:
        nim.close()


def test_learnharness_plugin_only_exports_selection(tmp_path):
    path = Path("src/friday/skills/learnharness/backend.cjs").resolve()
    script = """
const mod = require(process.argv[1]);
const handlers = {};
const selected = { id:'chosen',title:'Fourier series',kind:'practice',
  pendingProblem:true,
  updatedAt:'2026-11-12T10:00:00Z',settings:{token:'private'},
  messages:['secret'] };
mod.activate({ learning: { listSessions: () => [selected,{id:'other',title:'hidden'}] },
  handle: (name,fn) => handlers[name]=fn });
if (handlers.choices().length !== 2) throw Error('Missing choices');
console.log(JSON.stringify(handlers.export(['chosen'])));
"""
    value = subprocess.run(
        ["node", "-e", script, str(path)],
        cwd=tmp_path,
        timeout=10,
        check=True,
        capture_output=True,
        text=True,
    )
    assert json.loads(value.stdout) == {
        "format": "friday-study-v1",
        "sessions": [dict(STUDY, updated_at="2026-11-12T10:00:00.000Z")],
    }


def dashboard(folder, mock):
    (folder / "dashboard.json").write_text(
        json.dumps({"instance": "local", "port": 7801, "host": "127.0.0.1"})
    )
    (folder / "agent-token").write_text("x" * 43)
    assert is_sensitive_file(folder / "agent-token")
    root = "http://127.0.0.1:7801/api/"
    for endpoint, body in {
        "instance": {"instance": "local"},
        "outbox": {"pending": [{"subject": "private"}]},
        "conversations": [{"status": "needs_human", "email": "secret"}],
        "leads": {"leads": [{"status": "new", "message": "hidden"}]},
        "social": {"waiting": []},
        "texting": {"pending": []},
    }.items():
        mock.get(root + endpoint).respond(json=body)
    return root


def test_sellbird_minimum_data_and_disconnect(setup, tmp_path, runtime, respx_mock):
    root = dashboard(tmp_path, respx_mock)
    client, engine = setup()
    with client as c:
        assert access(c, SELLBIRD, folder=str(tmp_path)).is_success
        engine.generate.return_value = proposal(SELLBIRD)
        result = ask(c, "Is any outreach waiting for my decision?")
        assert "Emails" in result.text and "Sellbird" in result.text
        assert len(respx_mock.calls) == 12
        for call in respx_mock.calls:
            req = call.request
            assert req.method == "GET"
            assert ("authorization" in req.headers) == (
                str(req.url) != root + "instance"
            )
        for value in ("secret", "hidden", "private", "x" * 43):
            assert value not in result.text + str(runtime.call_args_list)
        respx_mock.get(root + "instance").respond(json={"instance": "replacement"})
        response = c.app.state.agent.run("Any leads for review?")
        assert len(respx_mock.calls) == 13
        assert not response.tool_results[0].success and SELLBIRD not in offered(c)


def test_failed_setup_policy_and_undeclared_arguments(setup, runtime, monkeypatch):
    client, _ = setup()
    with client as c:
        path = ROOT + "/integrations/" + GITHUB
        assert c.post(path, json={"approved": True, "grants": []}).status_code == 400
        assert (
            c.post(
                path,
                json={"approved": True, "grants": APPS[GITHUB][3], "command": "bad"},
            ).status_code
            == 422
        )
        runtime.assert_not_called()
        executor = c.app.state.agent._executor
        policy = MagicMock()
        policy.check.return_value = False
        monkeypatch.setattr(executor, "_capability_policy", policy)
        assert access(c, GITHUB).status_code == 400
        runtime.assert_not_called()
        policy.check.return_value = True
        runtime.side_effect = ReviewError("Test failed")
        assert access(c, GITHUB).status_code == 400 and GITHUB not in offered(c)


def test_disconnect_during_setup_prevents_registration(setup, runtime):
    client, _ = setup()
    with client as c:
        manager = c.app.state.repository_skills.integrations

        def disconnect(image, payload, check):
            manager.disable(GITHUB)
            return {"text": "Friday verification"}

        runtime.side_effect = disconnect
        assert access(c, GITHUB).status_code == 400
        runtime.assert_called_once()
        assert GITHUB not in manager.tools and GITHUB not in offered(c)


def test_source_deadline_is_shared_across_requests(monkeypatch, respx_mock):
    from friday.skills import approved_sources

    clock = MagicMock()
    clock.monotonic.return_value = 0
    monkeypatch.setattr(approved_sources, "time", clock)
    root = "https://api.github.com/repos/example/studio"
    respx_mock.get(root).respond(json={"description": "sample"})

    def slow_read(request):
        clock.monotonic.return_value = 13
        return approved_sources.httpx.Response(200, text="Late data")

    respx_mock.get(root + "/readme").mock(side_effect=slow_read)
    with pytest.raises(ReviewError, match="too long"):
        public_payload(GITHUB, "https://github.com/example/studio", lambda: None)
    assert len(respx_mock.calls) == 2


def test_verified_public_issue_read_and_model_isolation(setup, runtime, respx_mock):
    client, engine = setup()
    with client as c:
        assert access(c, GITHUB).is_success
        root = "https://api.github.com/repos/example/studio/issues/12"
        respx_mock.get(root).respond(json={"title": "Fix headings", "body": "demo"})
        respx_mock.get(root + "/comments?per_page=50").respond(json=[])
        engine.generate.return_value = {"content": "The heading is too small."}
        response = ask(c, "What's the problem described in " + URL + "?")
        assert "heading" in response.text and URL in response.text, response.text[:500]
        assert runtime.call_count == 2 and runtime.call_args.args[1]["target"] == URL
        assert not engine.generate.call_args.kwargs.get("tools")
        assert all(
            "Authorization" not in call.request.headers for call in respx_mock.calls
        )
        engine.generate.return_value = proposal("calculator", expression="1+2")
        result = c.app.state.agent.run("Summarize " + URL)
        assert "verify a summary" in result.content and len(result.tool_results) == 1


def test_captions_and_missing_track(setup, runtime, respx_mock):
    client, engine = setup()
    with client as c:
        assert access(c, YOUTUBE).is_success
        response = {"videoDetails": {"videoId": "abcdefghijk", "title": "Ocean"}}

        def watch():
            respx_mock.get(WATCH).respond(
                text="var ytInitialPlayerResponse = " + json.dumps(response) + ";"
            )

        watch()
        r = ask(c, "What is covered in this talk? " + WATCH)
        assert NO_CAPTIONS in r.text, r.text[:500]
        engine.generate.assert_not_called()
        track = "https://www.youtube.com/api/timedtext?v=abcdefghijk"
        response["captions"] = {
            "playerCaptionsTracklistRenderer": {
                "captionTracks": [{"languageCode": "en", "baseUrl": track}]
            }
        }
        watch()
        respx_mock.get(track + "&fmt=vtt").respond(
            text="WEBVTT\n00:00:00.000 --> 00:00:01.000\nWaves"
        )
        engine.generate.return_value = {"content": "Waves."}
        assert "Waves" in ask(c, "Summarize " + WATCH, False, "again").text
        assert runtime.call_args.args[1]["vtt"].endswith("Waves")
        response["captions"]["playerCaptionsTracklistRenderer"]["captionTracks"][0][
            "baseUrl"
        ] = "https://bad.invalid"
        watch()
        with pytest.raises(ReviewError):
            public_payload(YOUTUBE, WATCH, lambda: None)


@pytest.mark.parametrize(
    "url",
    [
        "http://github.com/example/studio",
        "https://github.com/a/..",
        URL + "/files",
        URL + "?private=1",
        "https://youtu.be/--help",
        WATCH + "&v=abcdefghijk",
        "https://youtube.com@evil.test/watch?v=abcdefghijk",
    ],
)
def test_only_bound_targets(url):
    assert target(url) is None
    assert selected_link("Do not open " + WATCH) is None
    assert selected_link(URL + " " + WATCH) is None


def test_offline_command_and_fail_closed_protocol(monkeypatch):
    monkeypatch.setattr(isolated, "_docker", lambda: ["docker"])
    monkeypatch.setenv("GITHUB_TOKEN", "sentinel")
    command = isolated.command(IMAGE, "demo")
    assert {
        "--read-only",
        "--network=none",
        "--cap-drop=ALL",
        "--user=65534:65534",
        "--pull=never",
        "--security-opt=no-new-privileges",
        IMAGE,
    } <= set(command)
    assert "sentinel" not in str(isolated._env()) and "--volume" not in command
    with pytest.raises(ReviewError):
        isolated.command("other:latest", "demo")
    response = io.BytesIO(
        b'{"jsonrpc":"2.0","method":"tools/call","id":1,"result":{}}\n'
    )
    pipe = isolated._Pipe(
        SimpleNamespace(stdin=io.BytesIO(), stdout=response), lambda: None
    )
    from friday.mcp.protocol import MCPRequest

    with pytest.raises(ReviewError):
        pipe.send(MCPRequest("tools/call", {"name": "send", "arguments": {}}, 1))
    with pytest.raises(ReviewError):
        pipe.send(MCPRequest("initialize", {}, 1))


def test_mcp_client_calls_exactly_show_needs_you():
    tiles = [dict(label=k, value=v) for k, v in SELL_COUNTS.items()]
    output = (
        "ready\n"
        + json.dumps({"jsonrpc": "2.0", "id": 1, "result": {"capabilities": {}}})
        + "\n"
    )
    output += (
        json.dumps(
            {
                "jsonrpc": "2.0",
                "id": 2,
                "result": {"structuredContent": {"kind": "needs_you", "tiles": tiles}},
            }
        )
        + "\n"
    )
    stdin = MagicMock()
    proc = SimpleNamespace(stdin=stdin, stdout=io.BytesIO(output.encode()))
    assert isolated._exchange(proc, {"kind": "sellbird"}, lambda: None) == SELL_COUNTS
    calls = [json.loads(c.args[0]) for c in stdin.write.call_args_list]
    assert [c["method"] for c in calls[1:]] == [
        "initialize",
        "notifications/initialized",
        "tools/call",
    ]
    assert calls[-1]["params"] == {"name": "show_needs_you", "arguments": {}}


def test_revocation_while_reading_drops_content(setup, runtime, respx_mock):
    client, engine = setup()
    with client as c:
        assert access(c, GITHUB).is_success
        root = "https://api.github.com/repos/example/studio"
        respx_mock.get(root).respond(json={"description": "sample"})
        respx_mock.get(root + "/readme").respond(text="private sentinel")
        manager = c.app.state.repository_skills.integrations

        def stop(image, payload, check):
            manager.tools[GITHUB].revoked.set()
            return {"text": "private sentinel", "title": "data"}

        runtime.side_effect = stop
        r = ask(c, "Read https://github.com/example/studio")
        assert "private sentinel" not in r.text
        engine.generate.assert_not_called()
        assert GITHUB not in offered(c)


def test_isolation_timeout_kills_only_the_owned_container(monkeypatch):
    monkeypatch.setattr(isolated, "_docker", lambda: ["docker"])
    proc = MagicMock()
    proc.poll.return_value = None
    command = MagicMock(return_value=proc)
    cleanup = MagicMock()
    monkeypatch.setattr(isolated.subprocess, "Popen", command)
    monkeypatch.setattr(isolated.subprocess, "run", cleanup)
    with pytest.raises(ReviewError, match="timed out"):
        isolated.run(IMAGE, {"kind": "github"}, lambda: None, timeout=0)
    args = command.call_args.args[0]
    name = args[args.index("--name") + 1]
    assert name.startswith("friday-read-")
    proc.kill.assert_called_once()
    assert cleanup.call_args.args[0] == ["docker", "rm", "-f", name]


def test_permissions_cannot_be_extended_by_model(setup, runtime, respx_mock):
    client, engine = setup()
    with client as c:
        assert access(c, GITHUB).is_success
        engine.generate.return_value = proposal(GITHUB, url=URL)
        r = c.app.state.agent.run("How are things?")
        assert not r.tool_results[0].success
        assert runtime.call_count == 1 and not respx_mock.calls
        engine.generate.return_value = proposal(GITHUB)
        r = c.app.state.agent.run("Do not open " + URL)
        assert not r.tool_results[0].success
        assert runtime.call_count == 1 and not respx_mock.calls


def test_cancel_during_container_launch_prevents_output(monkeypatch):
    monkeypatch.setattr(isolated, "_docker", lambda: ["docker"])
    proc = MagicMock()
    proc.poll.return_value = None
    monkeypatch.setattr(isolated.subprocess, "Popen", lambda *a, **kw: proc)
    monkeypatch.setattr(isolated.subprocess, "run", MagicMock())
    calls = []

    def check():
        if calls:
            raise ReviewError("cancelled")
        calls.append(True)

    with pytest.raises(ReviewError, match="cancelled"):
        isolated.run(IMAGE, {"kind": "github"}, check)
    proc.kill.assert_called_once()
