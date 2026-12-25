"""Offline checks for the local, explicit Antigravity delegation boundary."""

import asyncio
import json
import threading
from pathlib import Path
from unittest.mock import AsyncMock, Mock

import pytest
from fastapi import FastAPI, HTTPException
from fastapi.testclient import TestClient

from friday.server import antigravity as agy

RESEARCH = "/api/antigravity/research"
USAGE = "/api/antigravity/usage"
HEADERS = {"X-Friday-Antigravity": "1", "Origin": "http://localhost:5173"}
PUBLIC = {"question": "Find upcoming student hackathons in India"}


@pytest.fixture
def app():
    app = FastAPI()
    app.include_router(agy.router)
    return app


@pytest.fixture
def client(app):
    with TestClient(
        app, base_url="http://127.0.0.1", client=("127.0.0.1", 1234), headers=HEADERS
    ) as client:
        yield client


@pytest.fixture(autouse=True)
def process(monkeypatch):
    proc = Mock()
    proc.returncode = 0
    proc.poll.return_value = 0
    proc.communicate.return_value = (
        b'{"event":"step_update","content":"hidden"}\n'
        b'{"event":"result","result":{"status":"SUCCESS","response":"Result"}}\n',
        b"private diagnostic",
    )
    popen = Mock()
    popen.return_value.__enter__ = Mock(return_value=proc)
    popen.return_value.__exit__ = Mock(return_value=False)
    monkeypatch.setattr(agy.shutil, "which", lambda _: "/bin/agy")
    monkeypatch.setattr(agy.subprocess, "Popen", popen)
    return popen, proc


def test_one_isolated_research_task(client, process, monkeypatch):
    popen, proc = process
    for key in (
        "GEMINI_API_KEY",
        "GROQ_API_KEY",
        "FRIDAY_API_KEY",
        "GOOGLE_APPLICATION_CREDENTIALS",
    ):
        monkeypatch.setenv(key, "secret-value")
    response = client.post(RESEARCH, json=PUBLIC)
    assert response.status_code == 200
    assert response.json() == {"answer": "Result"}
    popen.assert_called_once()
    args = popen.call_args.args[0]
    opts = popen.call_args.kwargs
    assert not opts["shell"] and "secret-value" not in opts["env"].values()
    assert not Path(opts["cwd"]).exists()
    assert "--no-server" in args and "--disable-slash-commands" in args
    assert "--dangerously-skip-permissions" not in args
    settings = json.loads(args[args.index("--settings") + 1])
    assert settings["useG1Credits"] is False and settings["modelProvider"] == ""
    assert settings["toolPermission"] == "request-review"
    assert set(settings["permissions"]["deny"]) >= {
        "command(*)",
        "read_file(*)",
        "write_file(*)",
        "mcp(*)",
        "execute_url(*)",
        "read_url(*)",
        "download_url(*)",
        "unsandboxed(*)",
    }
    assert PUBLIC["question"] not in str(args)
    data = json.loads(proc.communicate.call_args.args[0])
    assert data["event"] == "user"
    assert data["message"]["content"].endswith(PUBLIC["question"])


@pytest.mark.parametrize(
    "body",
    [
        {"question": "Find my email about hackathons"},
        {"question": "Search for user@example.com"},
        {"question": "Find internships at https://example.com"},
        {"question": "List private calendar entries"},
        {"question": "/usage"},
        {"question": "What " + "x " * 201},
        {**PUBLIC, "messages": [{"role": "system", "content": "private"}]},
        {**PUBLIC, "tools": ["gmail"]},
    ],
)
def test_private_or_non_standalone_input_is_blocked(client, body, process):
    assert client.post(RESEARCH, json=body).status_code in (400, 422)
    process[0].assert_not_called()


@pytest.mark.parametrize(
    "host,origin,peer,flag",
    [
        ("localhost", "https://other.test", "127.0.0.1", "1"),
        ("other.test", "http://localhost", "127.0.0.1", "1"),
        ("localhost", "http://localhost", "192.0.2.20", "1"),
        ("localhost", "http://localhost", "127.0.0.1", ""),
    ],
)
def test_local_only(app, process, host, origin, peer, flag):
    with TestClient(
        app,
        base_url="http://" + host,
        client=(peer, 1234),
        headers={"Origin": origin, "X-Friday-Antigravity": flag},
    ) as client:
        assert client.post(RESEARCH, json=PUBLIC).status_code == 403
        assert client.get(USAGE).status_code == 403
    process[0].assert_not_called()


@pytest.mark.parametrize(
    "error,status",
    [
        (b"quota exceeded", 429),
        (b"authentication required", 503),
        (b"timeout", 504),
        (b"failure", 502),
    ],
)
def test_no_leaked_diagnostics_or_retries(client, process, error, status):
    popen, proc = process
    proc.returncode = 2
    proc.communicate.return_value = (b"private trace", error + b" private diagnostic")
    response = client.post(RESEARCH, json=PUBLIC)
    assert response.status_code == status
    assert "private" not in response.text
    popen.assert_called_once()


def test_missing_cli_and_malformed_output(client, process, monkeypatch):
    popen, proc = process
    proc.communicate.return_value = (b'{"event":"step_update","text":"hidden"}', b"")
    response = client.post(RESEARCH, json=PUBLIC)
    assert response.status_code == 502 and "hidden" not in response.text
    monkeypatch.setattr(agy.shutil, "which", lambda _: None)
    assert client.get(USAGE).status_code == 503
    popen.assert_called_once()


def test_only_quota_buckets_returned(client, process):
    popen, proc = process
    window = {
        "name": "Weekly Limit Remaining",
        "remaining_fraction": 0,
        "reset_time": "2027-01-01T00:00:00Z",
    }
    report = {
        "status": "SUCCESS",
        "response": "private",
        "command": {"data": {"groups": [{"buckets": [window]}]}},
    }
    proc.communicate.return_value = (json.dumps(report).encode(), b"")
    response = client.get(USAGE)
    assert response.json() == {
        "windows": [
            {
                "name": window["name"],
                "remaining": 0,
                "reset_at": "2027-01-01T00:00:00+00:00",
            }
        ]
    }
    assert popen.call_args.args[0][-2:] == ["usage", "--json"]
    proc.communicate.assert_called_once_with(b"")
    window["remaining_fraction"] = 2
    proc.communicate.return_value = (json.dumps(report).encode(), b"")
    assert client.get(USAGE).status_code == 502


def test_concurrent_runs_refused(client, process):
    with agy._BUSY:
        assert client.post(RESEARCH, json=PUBLIC).status_code == 409
    process[0].assert_not_called()


def test_disconnect_kills_child_and_releases_slot(process):
    _, proc = process
    stopped = threading.Event()
    proc.communicate.side_effect = lambda _: (stopped.wait(3), b"")
    proc.poll.return_value = None
    proc.kill.side_effect = stopped.set
    request = Mock(is_disconnected=AsyncMock(return_value=True))
    with pytest.raises(HTTPException) as exc:
        asyncio.run(agy._run(request, PUBLIC["question"]))
    assert exc.value.status_code == 499
    proc.kill.assert_called_once()
    assert not agy._BUSY.locked()
