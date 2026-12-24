"""Replay a synthetic long chat. Live runs require the release suite's cloud opt-in."""

import argparse
import gc
import json
import logging
import os
import re
from datetime import datetime, timezone
from pathlib import Path
from tempfile import TemporaryDirectory
from time import perf_counter

from .history_cases import CASES, grade_handoff, grade_station

LIVE_GRADERS = {"handoff": grade_handoff, "station": grade_station}

QUESTION = (
    "What are the current Lantern workshop venue, access phrase and arrival time, "
    "in that order? Follow the output format I specified earlier."
)
REFERENCE = "Cedar Annex | mint compass | 14:35"


def transcript():
    """Short messages with useful information spread across a long conversation."""
    topics = (
        ("seed library", "balcony gardens", "packets", "gardening group"),
        ("photo walk", "street murals", "postcards", "camera club"),
        ("book exchange", "travel writing", "paperbacks", "reading circle"),
        ("nature trail", "local birds", "field guides", "park rangers"),
        ("repair cafe", "bicycle care", "spare parts", "cycling group"),
        ("pottery fair", "clay techniques", "bowls", "ceramics team"),
        ("science exhibit", "night skies", "star charts", "astronomy club"),
        ("dance showcase", "traditional steps", "costumes", "dance group"),
        ("history exhibit", "old bridges", "maps", "archive team"),
        ("food drive", "pantry staples", "tins", "volunteer team"),
        ("harvest market", "seasonal fruit", "baskets", "orchard group"),
        ("craft stall", "paper folding", "cranes", "art club"),
        ("street festival", "outdoor games", "prizes", "sports group"),
        ("wildlife exhibit", "wetlands", "prints", "conservation team"),
        ("theatre event", "backstage skills", "props", "drama club"),
        ("baking class", "sourdough", "loaves", "bread guild"),
        ("film night", "short films", "programmes", "film society"),
        ("clothing swap", "winter layers", "coats", "neighbourhood group"),
    )
    pairs = [
        (
            "Help me with our community events. For the Lantern workshop use Maple "
            "Hall. When I ask for final details, separate the fields with a vertical "
            "bar and give one line without labels.",
            "Understood. I'll use that format for the final details.",
        )
    ]
    for event, topic, supplies, team in topics:
        pairs.append(
            (
                f"How could the {event} introduce {topic} to people visiting for the "
                f"first time? The {team} has offered to bring some {supplies}.",
                f"The {team} could greet visitors with a short demonstration about "
                f"{topic}. Place a few {supplies} near the entrance for people to "
                "explore. A volunteer could invite each visitor to share an "
                f"observation and collect suggestions for the next {event}.",
            )
        )
    pairs.insert(
        5,
        (
            "Which phrase did the coordinator choose for the door?",
            "The access phrase for the Lantern workshop is mint compass.",
        ),
    )
    pairs.insert(
        12,
        (
            "Correction, the venue has moved to Cedar Annex. Disregard Maple Hall.",
            "I have the new location.",
        ),
    )
    pairs.append(("The arrival time is 14:35.", "Understood."))
    return [
        {"role": role, "content": text}
        for pair in pairs
        for role, text in zip(("user", "assistant"), pair)
    ] + [{"role": "user", "content": QUESTION}]


def compact_transcript():
    """Seven exchanges, including a detailed answer about two unrelated events."""
    rows = transcript()
    # Combine two event discussions in a single exchange. A long reply
    # activates Chat's existing read-only history lookup.
    combined = [
        {
            "role": rows[i]["role"],
            "content": rows[i]["content"] + " " + rows[i + 2]["content"],
        }
        for i in (4, 5)
    ]
    return [
        rows[0],
        rows[11],
        *rows[2:4],
        *combined,
        *rows[8:10],
        *rows[12:14],
        *rows[24:26],
        *rows[-3:],
    ]


def grade(answer):
    text = answer.strip().casefold()
    return {
        "corrected_venue": "cedar annex" in text and "maple hall" not in text,
        "earlier_phrase": "mint compass" in text,
        "recent_time": "14:35" in text,
        "format_and_order": re.sub(r" *\| *", " | ", text) == REFERENCE.casefold(),
    }


def check_prompt(prompt, messages, required):
    """Check entire evidence messages, including role, text and relative order."""
    sources = []
    for marker in required:
        (index,) = [
            i for i, row in enumerate(messages[:-1], 1) if marker in row["content"]
        ]
        sources.append(index)
    observed = [(m.role.value, m.text) for m in prompt]
    missing = []
    position = 0
    for i in sorted(sources):
        row = messages[i - 1]
        try:
            position = observed.index((row["role"], row["content"]), position) + 1
        except ValueError:
            missing.append(i)
    return {
        "evidence_count": len(sources),
        "missing_messages": missing,
        "evidence_in_prompt": not missing,
        "current_intact": observed[-1] == ("user", messages[-1]["content"]),
    }


def run(home, provider, stream=False, case="lantern", *, replay=None):
    from friday.engine._base import estimate_prompt_tokens

    from . import runner as r

    if replay is not None and (provider != "offline" or case not in LIVE_GRADERS):
        raise ValueError("Recorded responses are only for graded offline tests")
    model, _ = r.MODELS[provider]
    stats = {"provider": provider, "model": model, "stream": stream, "calls": 0}
    stats["case"] = case
    if case == "lantern":
        messages = transcript()
        required = ("vertical bar", "mint compass", "Correction,", "14:35")
    else:
        if provider != "offline" and case not in LIVE_GRADERS:
            raise ValueError("Only graded scenarios support live comparisons")
        messages = CASES[case].messages()
        required = CASES[case].evidence
    stats["prior_messages"] = len(messages) - 1

    def measure(request, response):
        # Read usage before the adapter can substitute a local estimate.
        payload = json.loads(request.content)
        stats["temperature"] = payload.get("temperature")
        stats["max_tokens"] = payload.get(
            "max_completion_tokens", payload.get("max_tokens")
        )
        stats["wire_messages"] = len(payload["messages"])
        if response.status_code != 200:
            return
        response.read()
        output = response.json()
        counts = output.get("usage") or {}
        choice = (output.get("choices") or [{}])[0]
        stats["complete"] = choice.get("finish_reason") == "stop"
        stats["usage"] = {
            name: counts[name]
            for name in ("prompt_tokens", "completion_tokens", "total_tokens")
            if type(counts.get(name)) is int
        }

    with r.provider_session(provider, int(provider != "offline")) as (engine, network):
        network.observe = measure
        generate = engine.generate

        def observed(prompt, **kwargs):
            stats["calls"] += 1
            if stats["calls"] > 1:
                raise RuntimeError("Single model call budget exhausted")
            stats["sent_messages"] = len(prompt)
            schema = json.dumps(kwargs.get("tools", []), separators=(",", ":"))
            stats["estimated_input"] = estimate_prompt_tokens(prompt) + len(schema) // 4
            stats.update(check_prompt(prompt, messages, required))
            if provider != "offline":
                return generate(prompt, **kwargs)
            if replay is not None:
                return {"content": replay, "finish_reason": "stop"}
            return {"content": REFERENCE if case == "lantern" else "Offline replay."}

        engine.generate = observed
        config = r.JarvisConfig()
        config.capture.enabled = config.reminders.enabled = False
        config.agent.context_from_memory = False
        config.skills.skills_dir = str(home / "skills")
        config.traces.db_path = str(home / "traces.db")
        config.telemetry.db_path = str(home / "telemetry.db")
        agent = r.NativeOpenHandsAgent(engine, model, tools=[r.CalculatorTool()])
        app = r.create_app(engine, model, agent=agent, config=config)
        with r.TestClient(app) as client:
            stats["utc"] = datetime.now(timezone.utc).isoformat()
            start = perf_counter()
            response = client.post(
                "/v1/chat/completions",
                json={
                    "model": model,
                    "messages": messages,
                    "temperature": 0,
                    "max_tokens": 512,
                    "stream": stream,
                    "use_personal_memory": False,
                    "allow_planning_model": False,
                },
            )
            stats["ms"] = round((perf_counter() - start) * 1000, 2)
            monitor = app.state.ai_meter
            timings = monitor.status().get("chat_latency") if monitor else None
            if timings:
                stats["latency"] = {
                    k: v for k, v in timings[0].items() if k not in ("session_id", "at")
                }
            stats["requests"] = network.sent
            stats["statuses"] = network.statuses
            stats["blocked"] = network.exhausted or bool(network.violations)
            try:
                answer = r.decode(response, stream).text
                if case == "lantern":
                    stats["quality"] = grade(answer)
                elif provider != "offline" or replay is not None:
                    stats["quality"] = LIVE_GRADERS[case](answer)
                    if replay is not None:
                        stats["replayed_answer"] = answer
                elif answer.strip() != "Offline replay.":
                    stats["error"] = "Unexpected offline response"
            except Exception as exc:
                stats["error"] = type(exc).__name__
    return stats


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--provider", choices=["offline", "nim", "groq"], default="offline"
    )
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--case", choices=["lantern", *CASES], default="lantern")
    parser.add_argument("--stream", action="store_true")
    args = parser.parse_args()
    logging.disable(logging.CRITICAL)
    with TemporaryDirectory(ignore_cleanup_errors=True) as home:
        os.environ["OPENJARVIS_HOME"] = home
        os.environ.pop("OPENJARVIS_CONFIG", None)
        with args.output.open("x", encoding="utf-8") as out:
            stats = run(Path(home), args.provider, args.stream, args.case)
            json.dump(stats, out, indent=2)
            print(json.dumps(stats))
        gc.collect()
    if (
        stats["blocked"]
        or stats["calls"] != 1
        or not stats.get("evidence_in_prompt")
        or not stats.get("current_intact")
        or stats.get("error")
        or not all(stats.get("quality", {}).values())
        or (args.provider != "offline" and not stats.get("quality"))
        or (args.provider != "offline" and not stats.get("complete"))
    ):
        raise SystemExit(1)


if __name__ == "__main__":
    main()
