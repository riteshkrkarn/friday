import pytest

from openjarvis.agents.specialists.research import (
    ResearchAgent,
    deadline_date,
    passages,
)
from openjarvis.agents.specialists.sources import Evidence, SourceError

PAGE = "Header. Students are eligible. Deadline 2027-03-15. Bring a laptop."


def test_extractive_selection_has_no_history_tasks_or_tool_access():
    def read(key):
        if key == "2":
            raise SourceError("Unavailable")
        return Evidence(page=PAGE)

    def generate(messages):
        assert len(messages) == 2 and messages[1].role.value == "user"
        assert "laptop" in messages[1].text
        return {
            "content": '{"1":3}',
            "usage": {"prompt_tokens": 100, "other": "secret"},
        }

    result = ResearchAgent().run(read, 2, generate, lambda: False)
    (finding,) = result.findings
    assert passages(PAGE)[finding.deadline] == "Deadline 2027-03-15."
    assert passages(PAGE)[finding.excerpt] == "Bring a laptop."
    assert result.usage == {"prompt_tokens": 100} and "Source 2" in result.gaps[0]


@pytest.mark.parametrize(
    "value",
    [
        {"content": '{"1":-1}'},
        {"content": '{"1":true}'},
        {"content": '{"unknown":1}'},
        {"content": "I saved your task"},
        {"content": '{"1":0}', "tool_calls": [{"name": "delete"}]},
        TimeoutError("private key"),
    ],
)
def test_untrusted_outputs_never_become_facts_or_tool_requests(value):
    def generate(messages):
        if isinstance(value, Exception):
            raise value
        return value

    result = ResearchAgent().run(
        lambda _: Evidence(page=PAGE), 1, generate, lambda: False
    )
    assert result.gaps and result.findings[0].excerpt == 0
    assert "private key" not in repr(result) and "saved" not in repr(result)


def test_cancel_does_not_dispatch_more_work():
    calls = []

    def once(key):
        calls.append(key)
        return Evidence(page=PAGE)

    ResearchAgent().run(
        once, 3, lambda _: pytest.fail("inference"), lambda: bool(calls)
    )
    assert calls == ["1"]


@pytest.mark.parametrize(
    "line",
    [
        "Deadline next week",
        "No deadline 2027-03-15",
        "Opens 2027-03-15",
        "Due 2027-02-31",
        "Deadline 2027-03-05 or 2027-03-15",
    ],
)
def test_ambiguous_dates_are_not_scheduled(line):
    assert deadline_date(line) is None


@pytest.mark.parametrize("content", ["student@example.test", "password=exampleonly"])
def test_sensitive_pages_do_not_reach_selector(content):
    def read(key):
        return Evidence(
            page=PAGE if key == "1" else f"Contact {content}. Students eligible."
        )

    result = ResearchAgent().run(
        read, 2, lambda _: pytest.fail("sent sensitive batch"), lambda: False
    )
    assert len(result.findings) == 2 and not result.usage
    assert "sensitive" in result.gaps[0] and content not in repr(result)
