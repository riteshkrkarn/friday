"""Network-blocked comparison of native Chat prompts. No generated answers."""

import json
from unittest.mock import patch

from friday.agents._stubs import AgentContext
from friday.agents.native_openhands import NativeOpenHandsAgent
from friday.core.types import Message, Role, ToolResult
from friday.engine._base import messages_to_dicts
from friday.tools.web_search import WebSearchTool
from tests.release import long_chat, runner
from tests.release.history_cases import CASES


def scenarios():
    yield "short", [], "What is a hackathon?", (), []
    for name, case in CASES.items():
        yield name, case.messages()[:-1], case.question, case.evidence, []
    yield (
        "lantern",
        long_chat.transcript()[:-1],
        long_chat.QUESTION,
        (
            "vertical bar",
            "mint compass",
            "Correction,",
            "14:35",
        ),
        [],
    )
    details = (
        "Eligibility: Residents of India are eligible. Deadline: April 30, 18:00 IST."
    )
    question = (
        "Read https://example.com/hackathon and tell me who is eligible "
        "and when applications close."
    )
    filler = "Event schedule and sponsor biographies. "
    yield "short page", [], question, (details,), [filler * 110 + "\n" + details]
    yield (
        "long page",
        [],
        question,
        (details,),
        [filler * 240 + "\n" + details + "\n" + filler * 280],
    )
    openings = "Backend opening. Remote from Mumbai. Apply by 3 May."
    email = "Contact: team@example.test. Reference JOB-254."
    yield (
        "two sources",
        [],
        (
            "Compare https://example.com/jobs and https://example.com/teams "
            "for the remote backend opening. Include the contact. "
            "Draft only, never send."
        ),
        (openings, email),
        [
            "Company overview. " * 400 + "\n" + openings,
            "Our culture and company values. " * 240 + "\n" + email,
        ],
    )
    yield (
        "long reply",
        [
            {
                "role": "user",
                "content": "Research remote internships. Never submit applications.",
            },
            {
                "role": "assistant",
                "content": (
                    "Company overview. " * 500
                    + "\n"
                    + email
                    + "\n"
                    + "Onboarding notes. " * 500
                ),
            },
            {"role": "user", "content": "Actually, restrict this to India."},
            {"role": "assistant", "content": "Understood."},
        ],
        "What was the contact and reference for that internship?",
        ("Never submit applications.", "restrict this to India.", email),
        [],
    )
    yield (
        "tool loop",
        [],
        "Find the deadline for the India hackathon and the event contact.",
        (
            details,
            email,
        ),
        [filler * 150 + "\n" + details, filler * 160 + "\n" + email],
    )

    # Distinct prose for a mixed project brief.
    brief = "\n".join(row["content"] for row in CASES["handoff"].messages()[:-1])
    date = "Scholarship deadline moved to 11 June at 17:00 IST."
    yield (
        "project brief",
        [],
        ("Read https://example.com/brief and find the scholarship deadline."),
        (date,),
        [brief + "\n" + date],
    )
    yield (
        "permission reversal",
        [
            {
                "role": "user",
                "content": "Prepare an email to Mira at mira@example.test.",
            },
            {"role": "assistant", "content": "I can prepare the draft."},
            {
                "role": "user",
                "content": "Correction, never send this email. Draft only.",
            },
            {"role": "assistant", "content": "Understood."},
            *CASES["station"].messages()[:-1],
        ],
        "What are the email instructions for Mira?",
        ("mira@example.test", "never send this email. Draft only."),
        [],
    )
    yield (
        "job revision",
        [
            {
                "role": "user",
                "content": "Only remote engineering roles, based in India.",
            },
            {"role": "assistant", "content": "I can shortlist those roles."},
            *CASES["handoff"].messages()[:-1],
            {
                "role": "user",
                "content": "Actually, include hybrid roles in Mumbai too.",
            },
            {"role": "assistant", "content": "I will revise the shortlist."},
        ],
        "Which engineering roles qualify?",
        (
            "Only remote engineering roles, based in India.",
            "hybrid roles in Mumbai too.",
        ),
        [],
    )
    yield (
        "unstructured",
        [],
        ("Read https://example.com/requirements and identify the submission deadline."),
        (date,),
        [
            brief.replace("\n", " ")
            + " "
            + date
            + " "
            + " ".join(row["content"] for row in CASES["station"].messages()[:-1])
        ],
    )


def replay(name, rows, question, evidence, pages):
    prompts = []
    sizes = []
    context = AgentContext()
    for row in rows:
        context.conversation.add(Message(Role(row["role"]), row["content"]))

    def capture(messages, **options):
        prompts.append(list(messages))
        payload = {"messages": messages_to_dicts(messages)}
        if options.get("tools"):
            payload["tools"] = options["tools"]
        # Frozen across revisions, including schemas and message framing.
        size = len(json.dumps(payload, ensure_ascii=False, separators=(",", ":")))
        sizes.append((size + 3) // 4)
        if name == "tool loop" and len(sizes) <= 2:
            query = ("India hackathon", "event contact")[len(sizes) - 1]
            return {
                "content": "",
                "tool_calls": [
                    {
                        "name": "web_search",
                        "id": f"search{len(sizes)}",
                        "arguments": json.dumps({"query": query}),
                    }
                ],
            }
        return {"content": "Offline.", "finish_reason": "stop"}

    results = [
        ToolResult(tool_name="web_search", content=p, success=True) for p in pages
    ]
    with (
        runner.provider_session("offline", 0) as (engine, network),
        patch.object(WebSearchTool, "execute", side_effect=results) as search,
    ):
        engine.generate.side_effect = capture
        agent = NativeOpenHandsAgent(
            engine, "groq/openai/gpt-oss-120b", tools=[WebSearchTool()] if pages else []
        )
        agent.run(question, context=context)
        assert not network.sent and not network.violations and not network.exhausted
        assert search.call_count == len(pages)
    assert len(prompts) == (3 if name == "tool loop" else 1)
    assert all(
        any(m.role == Role.USER and m.text == question for m in p) for p in prompts
    )
    final = prompts[-1]
    hits = 0
    for marker in evidence:
        source = next((r for r in rows if marker in r["content"]), None)
        role = Role(source["role"]) if source else Role.TOOL
        hits += any(m.role == role and marker in m.text for m in final)
    return {
        "case": name,
        "estimated_input": sum(sizes),
        "steps": sizes,
        "retained": hits,
        "required": len(evidence),
    }


def benchmark():
    return [replay(*scenario) for scenario in scenarios()]


if __name__ == "__main__":
    print(json.dumps(benchmark(), indent=2))
