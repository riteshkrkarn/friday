"""Measure first and repeated Chat requests in one process without provider traffic."""

import argparse
import hashlib
import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory
from time import perf_counter


def replay(home, warm):
    from friday.core.chat_latency import measure
    from friday.engine._base import estimate_prompt_tokens

    from . import long_chat, runner
    from .test_history_cases import GROQ_REPLY

    case = long_chat.CASES["station"]
    messages = case.messages()
    payload = dict(
        model="mock",
        messages=messages,
        temperature=0,
        max_tokens=512,
        stream=False,
        use_personal_memory=False,
        allow_planning_model=False,
    )
    calls = []

    def recorded(prompt, **kwargs):
        # Start the same timing boundary on every replay. No adapter or HTTP.
        with measure("provider"):
            calls.append((list(prompt), kwargs.get("tools", [])))
            return {"content": GROQ_REPLY, "finish_reason": "stop"}

    config = runner.JarvisConfig()
    config.capture.enabled = config.reminders.enabled = False
    config.agent.context_from_memory = False
    config.skills.skills_dir = str(home / "skills")
    config.traces.db_path = str(home / "traces.db")
    config.telemetry.db_path = str(home / "telemetry.db")
    rows = []
    with runner.provider_session("offline", 0) as (engine, network):
        engine.generate = recorded
        agent = runner.NativeOpenHandsAgent(
            engine, "mock", tools=[runner.CalculatorTool()]
        )
        app = runner.create_app(engine, "mock", agent=agent, config=config)
        with runner.TestClient(app) as client:
            for i in range(warm + 1):
                start = perf_counter()
                response = client.post("/v1/chat/completions", json=payload)
                ms = round((perf_counter() - start) * 1000, 3)
                answer = runner.decode(response, False).text
                timing = app.state.ai_meter.status()["chat_latency"][0]
                assert timing["provider_count"] == 1 and len(calls) == 1
                assert timing["validation_count"] == 2 and timing["tool_count"] == 0
                prompt, tools = calls.pop()
                evidence = long_chat.check_prompt(prompt, messages, case.evidence)
                assert evidence["evidence_in_prompt"] and evidence["current_intact"]
                quality = long_chat.grade_station(answer)
                assert all(quality.values()), quality
                schema = json.dumps(tools, separators=(",", ":"))
                content = [(m.role.value, m.text) for m in prompt]
                rows.append(
                    dict(
                        request=i,
                        preprocessing_ms=timing["preprocessing_ms"],
                        server_ms=timing["total_ms"],
                        client_ms=ms,
                        messages=len(prompt),
                        estimated_input=estimate_prompt_tokens(prompt)
                        + len(schema) // 4,
                        prompt_sha256=hashlib.sha256(
                            json.dumps([content, tools], sort_keys=True).encode()
                        ).hexdigest(),
                        answer_sha256=hashlib.sha256(answer.encode()).hexdigest(),
                        checks=sum(quality.values()),
                    )
                )
        assert not (network.sent or network.exhausted or network.violations)
    return rows


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--warm", type=int, default=15)
    args = parser.parse_args()
    if args.warm < 1:
        parser.error("--warm must be positive")
    with TemporaryDirectory(ignore_cleanup_errors=True) as home:
        for key in (
            "FRIDAY_HOME",
            "FRIDAY_CONFIG",
            "OPENJARVIS_CONFIG",
            "FRIDAY_RUN_CLOUD_TESTS",
            "GROQ_API_KEY",
            "NIM_API_KEY",
            "METRICAI_API_KEY",
            "FRIDAY_METRICAI_ENABLED",
        ):
            os.environ.pop(key, None)
        os.environ["OPENJARVIS_HOME"] = home
        print(json.dumps(replay(Path(home), args.warm)))


if __name__ == "__main__":
    main()
