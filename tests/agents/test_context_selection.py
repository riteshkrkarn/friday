from friday.agents.history_selection import focused_answers
from friday.core.types import Message, Role


def test_middle_evidence_keeps_source_role_number_and_original_text():
    text = "Welcome.\n" * 900 + "Contact j@example.test by 3 May.\n" + "End.\n" * 700
    answer = Message(Role.ASSISTANT, text)
    original = [Message(Role.USER, "Never send."), answer]
    view = focused_answers(original, {id(answer): 18}, "What was the contact?")
    assert view[0] is original[0]
    assert view[1].role == Role.ASSISTANT
    assert view[1].metadata["_history_index"] == 18
    assert "Contact j@example.test by 3 May." in view[1].text
    assert len(view[1].text) < 1000 and original[1].text == text


def test_actions_and_unrecoverable_evidence_are_never_excerpted():
    answer = Message(Role.ASSISTANT, "Contact Alex.\n" * 600)
    for question in (
        "How do I send the contact?",
        "Compare all contacts.",
        "Continue.",
    ):
        assert focused_answers([answer], {id(answer): 4}, question)[0] is answer
    assert focused_answers([answer], {}, "What was the contact?")[0] is answer
