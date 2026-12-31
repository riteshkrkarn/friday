"""Bounded, read-only Chat responses built from the discovery catalog."""

import re
from urllib.parse import quote

from friday.hackathons.automation import schedule_status
from friday.hackathons.catalog import Catalog


def _link(event: dict) -> str:
    # Keep provider titles inside the link label even with Markdown punctuation.
    title = " ".join(event["title"].split())[:120]
    title = re.sub(r"([\\\[\]*_`<>])", r"\\\1", title)
    url = quote(event["url"], safe=":/?&=%@;,+#-~")
    return f"- [{title}]({url})"


def match_report(db_path: str, action: str) -> str:
    with Catalog(db_path) as catalog:
        if action == "new_hackathon_matches":
            summary = schedule_status(db_path)["summary"]
            if not summary:
                return "No match alerts yet. Check Schedule in Hackathons."
            events = summary["events"]
            total = len(events)
            heading = f"Match alert for {summary['day']}"
        else:
            kind = "possible" if action == "possible_hackathons" else "matched"
            data = catalog.browse(match=kind, limit=5)
            events, total = data["events"], data["total"]
            if not any(p.active for p in catalog.profiles().values()):
                return "Add or enable a saved filter in Hackathons to see matches."
            if not any(s["last_success_at"] for s in data["sources"].values()):
                return "No saved listings yet. Open Hackathons and choose Refresh."
            heading = (
                f"{total} {'event' if total == 1 else 'events'} in the local catalog."
            )
            if any(s["error"] for s in data["sources"].values()):
                heading += " A source failed to refresh. Results may be out of date."
    lines = [heading]
    for event in events[:5]:
        link = _link(event)
        if len(link) > 680:
            break
        lines.append(link)
    if total > len(lines) - 1:
        lines.append("Open Hackathons for the full list.")
    return "\n".join(lines)
