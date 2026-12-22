"""Server-owned, expiring reviews and durable, reversible Chat skill approvals."""

from __future__ import annotations

import difflib
import json
import logging
import re
import secrets
import time
from pathlib import Path

from openjarvis.security.file_utils import secure_write_json
from openjarvis.skills.integrations import Integrations, application
from openjarvis.skills.repository import RepositorySkill, inspect_file
from openjarvis.skills.sources.github import GitHubResolver
from openjarvis.skills.sources.public_github import ReviewError, Snapshot, parse_url

logger = logging.getLogger(__name__)


def describe_review(view):
    """Give text-only chat clients a useful summary without embedding remote markup."""
    items = view["items"]
    count = len(items)
    title = f"**GitHub preview** · {view['repo']} @ {view['commit'][:8]}"
    if not count:
        return title + "\n\nI couldn't find a supported document here."
    description = view["description"] or items[0]["description"]
    text = " ".join(description.split())[:400]
    text = re.sub(r"([\\\x60*_<>\[\]~|&!])", r"\\\1", text)
    if items[0]["kind"] == "reference":
        details = "I can use the README as a reference in Chat."
    else:
        noun = "document" if count == 1 else "documents"
        details = f"I found {count} {noun} to review."
    parts = [title, text, details + " Nothing has been installed."]
    return "\n\n".join(part for part in parts if part)


def _document(row):
    return {
        k: row[k]
        for k in (
            "repo",
            "url",
            "path",
            "commit",
            "description",
            "license",
            "content",
            "cue",
        )
    }


def _restore(document):
    url = document["url"]
    repo, _, _ = parse_url(url)
    if repo != document["repo"] or not re.fullmatch("[a-f0-9]{40}", document["commit"]):
        raise ReviewError("Invalid saved skill.")
    return Snapshot(
        repo,
        url,
        document["commit"],
        document["description"],
        document["license"],
        {document["path"]: document["content"]},
        [],
        (),
    )


class RepositorySkills:
    def __init__(self, agent, directory):
        self.agent = agent
        self.integrations = Integrations(agent)
        self.file = Path(directory).expanduser() / ".github-chat.json"
        self.records = {}
        self.reviews = {}
        self.tools = {}
        self.lock = agent._run_lock
        if self.file.exists():
            try:
                data = json.loads(self.file.read_text("utf-8"))
                if not isinstance(data, dict):
                    raise ValueError
                for key, record in data.items():
                    tool = self._tool(key, record["current"])
                    if type(record["enabled"]) is not bool:
                        raise ValueError
                    if record.get("previous"):
                        self._tool(key, record["previous"])
                    self.records[key] = record
                    self.tools[key] = tool
                self._bind()
            except (
                ValueError,
                KeyError,
                TypeError,
                AttributeError,
                OSError,
                RecursionError,
            ):
                logger.warning(
                    "Could not restore GitHub skills. Saved file left intact."
                )
                self.records = {}
                self.tools = {}
                self.file = None

    def _tool(self, key, doc):
        info, manifest = inspect_file(_restore(doc), doc["path"])
        if key != info["id"] or info["problem"]:
            raise ReviewError(info["problem"] or "This review is no longer valid.")
        cue = doc["cue"]
        if (
            not isinstance(cue, str)
            or not cue.strip()
            or not cue.isprintable()
            or len(cue) > 240
        ):
            raise ReviewError(
                "Enter a short, single-line description of when to use the skill."
            )
        tool = RepositorySkill(info, manifest, self.agent._executor, cue)
        existing = self.agent._executor._tools.get(tool.tool_id)
        if existing is not None and existing is not self.tools.get(key):
            raise ReviewError("A Chat tool already uses this name.")
        return tool

    def _bind(self):
        executor = self.agent._executor
        keep = [t for t in self.agent._tools if type(t) is not RepositorySkill]
        active = [
            tool for key, tool in self.tools.items() if self.records[key]["enabled"]
        ]
        self.agent._tools = [*keep, *active]
        executor._tools = {
            k: t for k, t in executor._tools.items() if type(t) is not RepositorySkill
        }
        executor._tools.update({t.tool_id: t for t in active})

    def _save(self, key, record=None):
        if self.file is None:
            raise ReviewError(
                "Check the saved GitHub skills file before making changes."
            )
        records = self.records.copy()
        tools = self.tools.copy()
        if record is None:
            records.pop(key)
            tools.pop(key)
        else:
            tool = self._tool(key, record["current"])
            if record["enabled"]:
                tool.check()
            records[key] = dict(record, revision=secrets.token_hex(12))
            tools[key] = tool
        try:
            secure_write_json(self.file, records)
        except OSError:
            raise ReviewError(
                "Friday could not save the skill. Check directory access."
            ) from None
        self.records, self.tools = records, tools
        self._bind()

    def installed(self):
        with self.lock:
            available = {e.spec.name for e in self.agent._executor.catalog.entries()}
            return [
                dict(
                    id=key,
                    name=tool.item["name"],
                    kind=tool.item["kind"],
                    tool=tool.tool_id,
                    repo=tool.item["repo"],
                    path=tool.item["path"],
                    link=tool.item["link"],
                    url=tool.item["url"],
                    commit=tool.item["commit"],
                    cue=r["current"]["cue"],
                    enabled=r["enabled"],
                    ready=tool.tool_id in available,
                    previous=(r.get("previous") or {}).get("commit"),
                )
                for key, r in self.records.items()
                for tool in [self.tools[key]]
            ]

    def preview(self, url):
        source = GitHubResolver.preview(url)
        rows = [inspect_file(source, p)[0] for p in source.files]
        with self.lock:
            token = secrets.token_urlsafe(24)
            for row in rows:
                record = self.records.get(row["id"], {})
                installed = record.get("current", {})
                row["revision"] = record.get("revision")
                row["installed"] = installed.get("commit")
                row["cue"] = installed.get("cue") or row["description"][:240]
                if installed and row["installed"] != source.commit:
                    # Avoid unbounded diff work on adversarial documents.
                    before = installed["content"].splitlines()
                    after = row["content"].splitlines()
                    if len(before) * len(after) <= 2000000:
                        row["diff"] = (
                            "\n".join(
                                difflib.unified_diff(
                                    before,
                                    after,
                                    "installed",
                                    "proposed",
                                    lineterm="",
                                )
                            )
                            or "No text changes."
                        )
                    else:
                        row["diff"] = "Large change. Check the full proposed document."
            actions = application(source.repo)
            view = dict(
                preview_id=token,
                integrations=actions,
                execution_status=(
                    "ready"
                    if actions and all(self.integrations.ready(k) for k in actions)
                    else "setup_required"
                    if actions
                    else "adapter_needed"
                    if source.paths
                    else "unsupported"
                ),
                repo=source.repo,
                commit=source.commit,
                license=source.license,
                description=source.description,
                notices=source.notices,
                items=rows,
            )
            while len(self.reviews) >= 12:
                self.reviews.pop(next(iter(self.reviews)))
            self.reviews[token] = (time.monotonic() + 900, view)
            return view

    def review(self, token):
        with self.lock:
            expires, view = self.reviews.get(token, (0, None))
            if not view or time.monotonic() >= expires:
                self.reviews.pop(token, None)
                raise ReviewError("This review expired. Paste the GitHub link again.")
            return view

    def install(self, token, key, commit, cue):
        with self.lock:
            view = self.review(token)
            row = next((item for item in view["items"] if item["id"] == key), None)
            if not row or commit != view["commit"]:
                raise ReviewError("Select a skill at the reviewed commit.")
            if row["problem"]:
                raise ReviewError(row["problem"])
            prior = self.records.get(key, {})
            if prior.get("revision") != row["revision"] or commit == row["installed"]:
                raise ReviewError(
                    "This skill changed. Review the current version again."
                )
            self._save(
                key,
                dict(
                    current=dict(
                        _document(row),
                        cue=cue.strip() if cue is not None else row["cue"],
                    ),
                    enabled=True,
                    previous=prior.get("current"),
                ),
            )
            # Older reviews cannot reinstall this choice after removal. Other
            # independent choices in the same preview remain available.
            for _, preview in self.reviews.values():
                for choice in preview["items"]:
                    if choice["id"] == key:
                        choice["revision"] = "used"
                        choice["installed"] = commit
            return {"status": "enabled", "tool": self.tools[key].tool_id}

    def change(self, key, action, commit):
        with self.lock:
            record = self.records.get(key)
            if not record or record["current"]["commit"] != commit:
                raise ReviewError("Refresh Skills to see the current version.")
            if action == "test":
                self.tools[key].check()
                return {"status": "passed"}
            if action == "remove":
                self._save(key)
            elif action == "rollback" and record.get("previous"):
                self._save(
                    key,
                    dict(
                        record, current=record["previous"], previous=record["current"]
                    ),
                )
            elif action in ("enable", "disable"):
                self._save(key, dict(record, enabled=action == "enable"))
            else:
                raise ReviewError("That action is unavailable.")
            return {"status": "ok"}
