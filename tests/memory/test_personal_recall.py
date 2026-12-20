import pytest
from fastapi.testclient import TestClient

from openjarvis.memory.personal import PersonalMemory, Scope
from openjarvis.memory.recall import for_chat, recall
from openjarvis.memory.timeline import correct
from tests.memory.test_personal_capture import personal_app


def test_rank_budget_and_source_order(tmp_path):
    m = PersonalMemory(tmp_path / "db")
    best = m.save("Internship budget for railway project", occurred=1, importance=1)
    for i in range(30):
        m.save(f"Random budget {i}")
    m.save("Internship budget " + "x" * 2500)
    result = recall(m, "Internship railway budget", limit=20, budget=400)
    assert result.records[0]["id"] == best
    assert len(result.records) <= 10 and len(result.prompt.encode()) <= 1600
    assert not recall(m, "nothing here").prompt


@pytest.mark.parametrize("stream", [True, False])
def test_chat_uses_only_authorized_evidence_and_skips_direct_lookups(tmp_path, stream):
    app, engine = personal_app(tmp_path)
    m = app.state.personal_memory
    m.save("Presentation topic is astronomy", shared=True)
    m.save("Private presentation details")
    m.save("Project presentation hidden", scope=Scope("local", "private"), shared=True)
    with TestClient(app) as client:

        def send(query, **extra):
            r = client.post(
                "/v1/chat/completions",
                json={
                    "messages": [{"role": "user", "content": query}],
                    "model": "mock",
                    "stream": stream,
                    **extra,
                },
            )
            assert r.status_code == 200
            return r.text

        assert "off" in send("What do you remember about presentation?")
        m.configure(recall=True, cloud=True)
        assert "astronomy" in send("What do you remember about presentation?")
        assert "matching shared memory" in send("Recall planets")
        send("List my open tasks")
        engine.generate.assert_not_called()
        send("Help draft the presentation")
        sent = "\n".join(msg.text for msg in engine.generate.call_args.args[0])
        assert (
            "astronomy" in sent
            and "Private presentation" not in sent
            and "hidden" not in sent
        )
        send("Help draft the presentation", use_personal_memory=False)
        assert "astronomy" not in str(engine.generate.call_args)
        m.configure(cloud=False)
        send("Help draft the presentation")
        assert "astronomy" not in str(engine.generate.call_args)


def test_dated_explicit_answers_and_conflict(tmp_path):
    m = PersonalMemory(tmp_path / "db")
    m.configure(recall=True, cloud=True)
    a = m.save("My mentor is Alexis", occurred=5, shared=True)
    correct(m, a, "My mentor is Taylor", effective=90000)

    def answer(text):
        return for_chat(m, text, m.scope, limit=5, budget=500).answer

    assert "Alexis" in answer("Recall mentor as of 1970-01-01")
    assert "Alexis" not in answer("Recall mentor")
    assert "Alexis" not in answer("Summarize my memories for 1970")
    m.save("My manager is Anne", shared=True)
    m.save("My manager is Rose", shared=True)
    assert "conflicting" in answer("Recall manager")
