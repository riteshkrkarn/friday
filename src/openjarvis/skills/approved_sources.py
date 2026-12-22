"""Read only the data the user chose, outside the third-party process."""

from __future__ import annotations

import json
import re
import stat
import time
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import parse_qs, urlencode, urlsplit

import httpx

from openjarvis.skills.sources.public_github import ReviewError

GITHUB = "public_repository"
YOUTUBE = "video_captions"
SELLBIRD = "outreach_reviews"
LEARN = "study_next"
NO_CAPTIONS = "I couldn't find public captions for this video. No audio was downloaded."
DASHBOARD = "Check the Sellbird data folder, agent token and running local dashboard."


def target(url):
    """The model cannot supply a URL, flags, a file path, or a second destination."""
    match = re.fullmatch(
        r"https://github\.com/([A-Za-z0-9-]{1,39})/([A-Za-z0-9_.-]{1,100})"
        r"(?:/(issues|pull)/([1-9]\d{0,9}))?/?",
        url,
    )
    if match and match[2].strip(".") and not match[2].endswith(".git"):
        return GITHUB, url.rstrip("/")
    try:
        parsed = urlsplit(url)
        if parsed.scheme != "https":
            return None
        if parsed.netloc in ("youtube.com", "www.youtube.com", "m.youtube.com"):
            if parsed.path == "/watch":
                ids = parse_qs(parsed.query).get("v", [])
                video = ids[0] if len(ids) == 1 else ""
            elif parsed.path.startswith("/shorts/"):
                video = parsed.path[8:]
            else:
                return None
        elif parsed.netloc == "youtu.be":
            video = parsed.path[1:]
        else:
            return None
        if re.fullmatch(r"[a-zA-Z0-9_-]{11}", video):
            return YOUTUBE, "https://www.youtube.com/watch?v=" + video
    except ValueError:
        pass
    return None


def _read_budget(check):
    # HTTP timeouts bound inactivity. Bound progress across the whole lookup too.
    deadline = time.monotonic() + 12

    def valid():
        check()
        if time.monotonic() >= deadline:
            raise ReviewError("The source took too long to respond.")

    return valid


def _get(client, url, check, *, headers=None, limit=1_000_000, optional=False):
    check()
    with client.stream("GET", url, headers=headers) as r:
        check()
        if r.status_code == 404 and optional:
            return ""
        if r.status_code != 200:
            raise ReviewError(
                "The source refused the read or is unavailable. Try again later."
            )
        data = bytearray()
        for part in r.iter_bytes():
            check()
            if len(data) + len(part) > limit:
                raise ReviewError("This source exceeded the read limit.")
            data.extend(part)
    return data.decode("utf-8-sig")


def _github(client, url, check):
    path = urlsplit(url).path
    chunks = path.split("/")
    base = "/repos/" + chunks[1] + "/" + chunks[2]
    if len(chunks) > 3:
        base += "/issues/" + chunks[4]
        second = base + "/comments?per_page=50"
    else:
        second = base + "/readme"
    root = "https://api.github.com"
    responses = {base: _get(client, root + base, check)}
    readme = second.endswith("/readme")
    responses[second] = _get(
        client,
        root + second,
        check,
        optional=readme,
        headers={"Accept": "application/vnd.github.raw"} if readme else {},
    )
    return {"kind": "github", "target": url, "responses": responses}


def _youtube(client, url, check):
    page = _get(client, url, check, limit=5_000_000)
    start = re.search(r"\bytInitialPlayerResponse\s*=\s*", page)
    if not start:
        raise ReviewError("YouTube did not return a public player response.")
    player, _ = json.JSONDecoder().raw_decode(page, start.end())
    video = url.split("=")[1]
    info = player.get("videoDetails", {})
    if info.get("videoId") != video:
        raise ReviewError("YouTube did not make this video available.")
    tracks = (
        player.get("captions", {})
        .get("playerCaptionsTracklistRenderer", {})
        .get("captionTracks", [])
    )
    if not tracks:
        raise ReviewError(NO_CAPTIONS)
    track = min(
        tracks, key=lambda t: (t.get("languageCode") != "en", t.get("kind") == "asr")
    )
    link = urlsplit(track["baseUrl"])
    params = parse_qs(link.query, keep_blank_values=True)
    lang = track["languageCode"]
    if (
        link.scheme != "https"
        or link.netloc != "www.youtube.com"
        or link.path != "/api/timedtext"
        or params.get("v") != [video]
        or not re.fullmatch(r"[a-zA-Z][\w-]{0,20}", lang)
    ):
        raise ReviewError("I couldn't verify the caption source.")
    params["fmt"] = ["vtt"]
    vtt = _get(
        client,
        "https://www.youtube.com/api/timedtext?" + urlencode(params, doseq=True),
        check,
    )
    if not vtt.lstrip().startswith("WEBVTT") or "-->" not in vtt:
        raise ReviewError(NO_CAPTIONS)
    return dict(
        kind="youtube",
        target=video,
        language=lang,
        title=info.get("title", "")[:200],
        vtt=vtt,
    )


def public_payload(key, url, check):
    if target(url) != (key, url):
        raise ReviewError("Use a single public GitHub or YouTube link in this message.")
    with httpx.Client(timeout=6, trust_env=False, follow_redirects=False) as client:
        read = _github if key == GITHUB else _youtube
        return read(client, url, _read_budget(check))


def _local(folder, name):
    path = Path(folder) / name
    if (
        not Path(folder).is_absolute()
        or str(path).startswith(("\\\\", "//"))
        or any(
            p.is_symlink() or getattr(p, "is_junction", lambda: False)()
            for p in (path, *path.parents)
        )
    ):
        raise ReviewError(DASHBOARD)
    mode = path.lstat()
    if not stat.S_ISREG(mode.st_mode) or mode.st_size > 4096:
        raise ReviewError(DASHBOARD)
    with path.open("rb") as f:
        data = f.read(4097)
    if len(data) > 4096:
        raise ReviewError(DASHBOARD)
    return data.decode("utf-8").strip()


@dataclass(frozen=True)
class Dashboard:
    folder: str
    instance: str
    port: int

    @classmethod
    def read(cls, folder):
        data = json.loads(_local(folder, "dashboard.json"))
        port = data["port"]
        if (
            data["host"] not in {"localhost", "127.0.0.1"}
            or type(port) is not int
            or not 1 <= port <= 65535
            or not isinstance(data["instance"], str)
            or not data["instance"]
        ):
            raise ReviewError(DASHBOARD)
        return cls(folder, data["instance"], port)

    def payload(self, check):
        check = _read_budget(check)
        check()
        if self.read(self.folder) != self:
            raise ReviewError("The Sellbird dashboard changed. Reconnect in Skills.")
        root = f"http://127.0.0.1:{self.port}/api/"
        with httpx.Client(timeout=3, trust_env=False, follow_redirects=False) as client:
            who = json.loads(_get(client, root + "instance", check, limit=4096))
            if who["instance"] != self.instance:
                raise ReviewError(DASHBOARD)
            check()
            token = _local(self.folder, "agent-token")
            if not re.fullmatch(r"[\w-]{32,256}", token, re.ASCII):
                raise ReviewError(DASHBOARD)

            def rows(path, field=None):
                raw = json.loads(
                    _get(
                        client,
                        root + path,
                        check,
                        headers={"Authorization": "Bearer " + token},
                        limit=2_000_000,
                    )
                )
                if field:
                    raw = raw[field]
                elif isinstance(raw, dict):
                    raw = raw["result"]
                if (
                    not isinstance(raw, list)
                    or len(raw) > 10000
                    or not all(isinstance(r, dict) for r in raw)
                ):
                    raise ReviewError(DASHBOARD)
                return raw

            # Never forward names, bodies, addresses, tokens or sign-in links.
            records = {
                "/api/outbox": {"pending": [{} for _ in rows("outbox", "pending")]},
                "/api/conversations": [
                    {"status": "needs_human"}
                    for r in rows("conversations")
                    if r.get("status") == "needs_human"
                ],
                "/api/leads": {
                    "leads": [
                        {"status": "new"}
                        for r in rows("leads", "leads")
                        if r.get("status") in {"new", "unreadable"}
                    ]
                },
                "/api/social": {"waiting": [{} for _ in rows("social", "waiting")]},
                "/api/texting": {"pending": [{} for _ in rows("texting", "pending")]},
            }
        return {"kind": "sellbird", "responses": records}
