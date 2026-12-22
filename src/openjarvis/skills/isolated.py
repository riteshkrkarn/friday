"""Run a single approved operation in an ephemeral offline Linux container."""

from __future__ import annotations

import json
import os
import queue
import re
import secrets
import shutil
import subprocess
import threading
import time

from openjarvis.mcp.client import MCPClient
from openjarvis.mcp.protocol import MCPResponse
from openjarvis.mcp.transport import MCPTransport
from openjarvis.skills.sources.public_github import ReviewError

TAG = "friday-skills:v1"
SETUP = "Start Docker and build friday-skills:v1 as described in Skills."
FAILED = "The isolated tool failed its check. Review setup in Skills."
MAX_LINE = 128 * 1024


def _docker():
    docker = shutil.which("docker")
    if not docker:
        raise ReviewError(SETUP)
    # Ignore remote contexts, remote daemon environment variables and credentials.
    host = (
        "npipe:////./pipe/docker_engine"
        if os.name == "nt"
        else "unix:///var/run/docker.sock"
    )
    return [docker, "--host", host]


def _env():
    return {
        k: os.environ[k]
        for k in (
            "SystemRoot",
            "WINDIR",
            "PATH",
            "TEMP",
            "TMP",
            "USERPROFILE",
            "HOME",
            "LOCALAPPDATA",
            "APPDATA",
        )
        if k in os.environ
    }


def local_image():
    try:
        image = (
            subprocess.run(
                [*_docker(), "image", "inspect", "--format", "{{.Id}}", TAG],
                capture_output=True,
                check=True,
                timeout=5,
                env=_env(),
            )
            .stdout.decode("ascii")
            .strip()
        )
    except (OSError, subprocess.SubprocessError, UnicodeError):
        raise ReviewError(SETUP) from None
    if not re.fullmatch(r"sha256:[0-9a-f]{64}", image):
        raise ReviewError(SETUP)
    return image


def command(image, name):
    if not re.fullmatch(r"sha256:[0-9a-f]{64}", image):
        raise ReviewError(SETUP)
    return [
        *_docker(),
        "run",
        "--rm",
        "-i",
        "--pull=never",
        "--name",
        name,
        "--network=none",
        "--read-only",
        "--cap-drop=ALL",
        "--security-opt=no-new-privileges",
        "--user=65534:65534",
        "--memory=384m",
        "--memory-swap=384m",
        "--cpus=1",
        "--pids-limit=48",
        "--log-driver=none",
        "--tmpfs=/tmp:rw,noexec,nosuid,nodev,size=32m,mode=1777",
        "--entrypoint=python",
        image,
        "-I",
        "-B",
        "-u",
        "/opt/friday/worker.py",
    ]


class _Pipe(MCPTransport):
    """Only correlate responses. Never dispatch server-initiated requests."""

    def __init__(self, proc, check):
        self.proc = proc
        self.check = check

    def write(self, line):
        self.check()
        self.proc.stdin.write((line + "\n").encode("utf-8"))
        self.proc.stdin.flush()

    def read(self):
        data = self.proc.stdout.readline(MAX_LINE + 1)
        if not data.endswith(b"\n") or len(data) > MAX_LINE:
            raise ReviewError(FAILED)
        self.check()
        return data.decode("utf-8").strip()

    def send(self, request):
        if request.method not in ("initialize", "tools/call") or (
            request.method == "tools/call"
            and request.params != {"name": "show_needs_you", "arguments": {}}
        ):
            raise ReviewError("Blocked an undeclared tool call.")
        self.write(request.to_json())
        data = json.loads(self.read())
        if (
            "method" in data
            or data.get("jsonrpc") != "2.0"
            or data.get("id") != request.id
            or "result" not in data
            or "error" in data
        ):
            raise ReviewError(FAILED)
        return MCPResponse(result=data["result"], id=request.id)

    def send_notification(self, request):
        if request.method != "notifications/initialized":
            raise ReviewError(FAILED)
        self.write(request.to_json())

    def close(self):
        self.proc.stdin.close()


def _exchange(proc, payload, check):
    pipe = _Pipe(proc, check)
    data = json.dumps(payload, ensure_ascii=False)
    if len(data.encode()) >= 4_000_000:
        raise ReviewError("This source is too large for an isolated read.")
    pipe.write(data)
    if payload["kind"] == "sellbird":
        if pipe.read() != "ready":
            raise ReviewError(FAILED)
        with MCPClient(pipe) as client:
            client.initialize()
            response = client.call_tool("show_needs_you", {})
            card = response.get("structuredContent", {})
            if response.get("isError") or card.get("kind") != "needs_you":
                raise ReviewError(FAILED)
            tiles = card["tiles"]
            counts = {t["label"]: t["value"] for t in tiles}
            if set(counts) != {
                "Emails",
                "Conversations",
                "Leads",
                "Posts and texts",
            } or any(
                type(v) is not int or not 0 <= v <= 20000 for v in counts.values()
            ):
                raise ReviewError(FAILED)
            return counts
    result = json.loads(pipe.read())
    if not isinstance(result.get("text"), str) or not isinstance(
        result.get("title"), str
    ):
        raise ReviewError(FAILED)
    return result


def _cleanup(name):
    try:
        subprocess.run(
            [*_docker(), "rm", "-f", name],
            timeout=4,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            env=_env(),
        )
    except (OSError, subprocess.SubprocessError, ReviewError):
        pass


def run(image, payload, check, timeout=14):
    """Bound the entire exchange, including blocked stdin, output reads and cleanup."""
    check()
    name = "friday-read-" + secrets.token_hex(12)
    try:
        proc = subprocess.Popen(
            command(image, name),
            env=_env(),
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
        )
    except OSError:
        raise ReviewError(SETUP) from None
    replies = queue.Queue(maxsize=1)

    def work():
        try:
            replies.put(_exchange(proc, payload, check))
        except Exception:
            replies.put(None)

    thread = threading.Thread(target=work, daemon=True)
    deadline = time.monotonic() + timeout
    thread.start()
    try:
        while time.monotonic() < deadline:
            check()
            try:
                value = replies.get(timeout=0.1)
            except queue.Empty:
                continue
            if value is None:
                raise ReviewError(FAILED)
            check()
            return value
        raise ReviewError("The isolated tool timed out.")
    finally:
        if not thread.is_alive():
            try:
                proc.stdin.close()
                proc.wait(timeout=1)
            except (OSError, subprocess.TimeoutExpired):
                pass
        if proc.poll() is None:
            proc.kill()
            _cleanup(name)
            try:
                proc.wait(timeout=1)
            except (OSError, subprocess.TimeoutExpired):
                pass
        thread.join(timeout=1)
        if not thread.is_alive():
            proc.stdout.close()
