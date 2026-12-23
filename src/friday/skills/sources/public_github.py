"""Inspect public GitHub files at a pinned commit without running code."""

from __future__ import annotations

import json
import re
import time
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from pathlib import PurePosixPath
from urllib.parse import quote, urlsplit

import httpx

MAX_FILE = 96 * 1024
MAX_TOTAL = 768 * 1024
MAX_FILES = 40


class ReviewError(ValueError):
    """Safe to show to the person reviewing a skill."""


def parse_url(url: str) -> tuple[str, str, str]:
    try:
        parts = urlsplit(url.strip())
    except ValueError:
        raise ReviewError("Invalid GitHub link.") from None
    path = parts.path.strip("/").split("/")
    if (
        len(url) > 500
        or not url.strip().isprintable()
        or parts.scheme != "https"
        or parts.netloc.lower() != "github.com"
        or parts.query
        or parts.fragment
        or len(path) < 2
        or not re.fullmatch(r"[A-Za-z0-9-]{1,39}", path[0])
        or not re.fullmatch(r"[A-Za-z0-9_.-]{1,104}", path[1])
        or any(p in {"", ".", ".."} for p in path)
        or any(not re.fullmatch(r"[\w.-]+", p) for p in path[2:])
        or (len(path) > 2 and (len(path) < 4 or path[2] not in ("tree", "blob")))
        or (len(path) == 4 and path[2] == "blob")
    ):
        raise ReviewError("Paste a public https://github.com/owner/repository link.")
    name = path[1].removesuffix(".git")
    if not name or name in {".", ".."}:
        raise ReviewError("Invalid repository name.")
    return f"{path[0]}/{name}", path[3] if len(path) > 2 else "HEAD", "/".join(path[4:])


def requested_repo(text: str) -> str | None:
    """Intercept bare links and explicit import requests, not general web research."""
    if len(text) > 800 or "github.com/" not in text.lower():
        return None
    match = re.fullmatch(
        r"\s*(?:(?:(?:can|could|would)\s+you\s+)?(?:please\s+)?"
        r"(?:install|import|add|preview|inspect|review)"
        r"(?:\s+(?:this|the|as|a|from|github|repo|repository|skill|skills|to|friday))*"
        r"\s*[:\-]?\s*)?(https://github\.com/[^\s<>]+?)"
        r"(?:\s+(?:as a skill|to friday|for friday)\??)?\s*",
        text,
        re.I,
    )
    if not match:
        return None
    url = match[1].removesuffix("?")
    # A link to an issue, PR or release remains an ordinary web lookup.
    if (
        text.strip() == url
        and len(url.rstrip("/").split("/")) > 5
        and not re.search(r"/(?:tree|blob)/", url)
    ):
        return None
    return url


@dataclass(frozen=True)
class Snapshot:
    repo: str
    url: str
    commit: str
    description: str
    license: str
    files: dict[str, str]
    notices: list[str]
    paths: tuple[str, ...]


def _read(client, url, limit):
    with client.stream("GET", url) as response:
        if response.status_code in (403, 429):
            raise ReviewError("GitHub limited this request. Try again later.")
        if response.status_code == 404:
            raise ReviewError(
                "GitHub could not find that public repository, revision or file."
            )
        if response.status_code != 200:
            raise ReviewError(
                "GitHub could not serve this link. Check its current address."
            )
        data = bytearray()
        for chunk in response.iter_bytes(16384):
            if len(data) + len(chunk) > limit:
                raise ReviewError("The GitHub response exceeds the inspection limit.")
            data.extend(chunk)
    return data.decode("utf-8-sig")


def inspect_public(url: str) -> Snapshot:
    repo, ref, within = parse_url(url)
    root = f"https://api.github.com/repos/{repo}"
    notices = []
    deadline = time.monotonic() + 40
    with httpx.Client(
        timeout=12,
        follow_redirects=False,
        headers={
            "User-Agent": "Friday-Skill-Preview",
            "Accept": "application/vnd.github+json",
        },
    ) as client:

        def api(path, limit=512 * 1024):
            return json.loads(_read(client, root + path, limit))

        try:
            info = api("")
            sha = api("/commits/" + quote(ref, safe=""), 4 * 1024 * 1024)["sha"]
            if not re.fullmatch(r"[0-9a-f]{40}", sha):
                raise ReviewError("GitHub did not return a pinned revision.")
            tree = api(f"/git/trees/{sha}?recursive=1", 8 * 1024 * 1024)
            if tree.get("truncated"):
                notices.append(
                    "GitHub truncated this tree. Some skills may be missing."
                )
            entries = {}
            for node in tree["tree"]:
                path = node["path"]
                if (
                    node["type"] != "blob"
                    or node.get("mode") not in {"100644", "100755"}
                    or len(path) > 450
                    or "\\" in path
                    or any(p in {"", ".", "..", ".git"} for p in path.split("/"))
                    or not path.isprintable()
                ):
                    continue
                entries[path] = node.get("size", 0)

            def priority(path):
                p = PurePosixPath(path.lower())
                if within and path != within and not path.startswith(within + "/"):
                    return 9
                if p.name in {"skill.md", "skill.toml"}:
                    return 0
                if p.name in {"readme.md", "readme", "readme.rst"}:
                    return 2 if str(p.parent) in (".", within.lower()) else 9
                if p.suffix == ".md" and p.parent.name == "skills":
                    return 1
                return 9

            choices = sorted(
                (priority(path), path) for path in entries if priority(path) < 9
            )
            total = 0
            wanted = []
            for category, path in choices:
                size = entries[path]
                if category == 2 and wanted:
                    break
                if (
                    size > MAX_FILE
                    or total + size > MAX_TOTAL
                    or len(wanted) >= MAX_FILES
                ):
                    if (
                        "Some files exceeded the review limits and were skipped."
                        not in notices
                    ):
                        notices.append(
                            "Some files exceeded the review limits and were skipped."
                        )
                    continue
                total += size
                wanted.append(path)
            if not wanted:
                notices.append(
                    "No supported skill or readable README here. An adapter is needed."
                )

            def fetch(path):
                if time.monotonic() > deadline:
                    raise ReviewError("GitHub took too long. Try a smaller folder.")
                raw = f"https://raw.githubusercontent.com/{repo}/{sha}/" + quote(
                    path, safe="/"
                )
                return _read(client, raw, MAX_FILE)

            with ThreadPoolExecutor(max_workers=4) as pool:
                files = dict(zip(wanted, pool.map(fetch, wanted), strict=True))
            if sum(len(t.encode()) for t in files.values()) > MAX_TOTAL:
                raise ReviewError("Repository documents exceed the inspection limit.")
            summary = str(info.get("description") or "").strip()
            if not summary:
                # A README-only project may have no GitHub About section.
                for path, raw in files.items():
                    if PurePosixPath(path).stem.lower() == "readme":
                        summary = next(
                            (
                                s.strip()
                                for s in raw.splitlines()
                                if len(s.strip()) > 24
                                and not s.lstrip().startswith(
                                    ("#", "!", "[", "<", "\x60", "http")
                                )
                            ),
                            "",
                        )
                        break
            return Snapshot(
                repo,
                url.strip(),
                sha,
                summary[:600],
                (info.get("license") or {}).get("spdx_id") or "Unknown",
                files,
                notices,
                tuple(entries),
            )
        except ReviewError:
            raise
        except (httpx.HTTPError, ValueError, KeyError, AttributeError, TypeError):
            raise ReviewError(
                "Could not read this repository from GitHub. Check the link and retry."
            ) from None
