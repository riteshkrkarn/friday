"""Fixed offline entry point for the pinned upstream applications.

The container has no network or host mounts. Supply the selected public response or
a redacted queue over stdin. No command line, URL fetch or user code from stdin.
"""

import contextlib
import io
import json
import signal
import sys
from pathlib import Path


def sellbird(payload):
    from sellbird.mcp_server import build_server

    class ReadOnly:
        async def get(self, path):
            return payload[path]

        async def _connection(self):
            # Cards can optionally request a dashboard navigation pass.
            # No navigation, sign-in or other POST is available here.
            raise PermissionError

    server = build_server(ReadOnly)
    print("ready", flush=True)
    server.run("stdio")


def reach(payload):
    from agent_reach.runtime.cli import main

    target = payload["target"]
    if payload["kind"] == "github":
        from agent_reach.channels import github

        def cached(path, *args):
            return payload["responses"][path].encode("utf-8")

        github._api_get = cached
        argv = ["github", "read", target, "--backend", "github-api"]
    else:
        from agent_reach.channels import youtube

        # The channel normally invokes yt-dlp twice. Feed its metadata and
        # caption reader a single host-approved public track instead.
        def cached_track(args, timeout, cwd=None):
            lang = payload["language"]
            if args[0] == "-J":
                return json.dumps(
                    {
                        "id": target,
                        "title": payload["title"],
                        "subtitles": {lang: [{"ext": "vtt"}]},
                    }
                )
            if args[0] != "--load-info-json" or not cwd:
                raise ValueError
            Path(cwd, "captions.vtt").write_text(payload["vtt"], encoding="utf-8")
            return ""

        youtube._run_ytdlp = cached_track
        argv = [
            "youtube",
            "subtitle",
            "--backend",
            "yt-dlp",
            "--lang",
            payload["language"],
            "--",
            target,
        ]
    output = io.StringIO()
    with contextlib.redirect_stdout(output):
        status = main(argv)
    data = json.loads(output.getvalue())
    if status or not data.get("ok"):
        raise ValueError
    item = data["items"][0]
    print(
        json.dumps(
            {
                "title": (item.get("title") or "")[:200],
                "text": (item.get("text") or "")[:14000],
            }
        )
    )


if __name__ == "__main__":
    # Linux container backstop if the Docker client disconnects.
    if hasattr(signal, "alarm"):
        signal.alarm(20)
    # The host waits for the ready line before writing the MCP handshake.
    packet = json.loads(sys.stdin.buffer.readline(4_000_000))
    if packet["kind"] == "sellbird":
        sellbird(packet["responses"])
    elif packet["kind"] in {"github", "youtube"}:
        reach(packet)
    else:
        sys.exit(2)
