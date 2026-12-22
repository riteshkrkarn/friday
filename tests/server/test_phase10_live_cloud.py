"""Opt-in checks of contextual revisions, one model call per synthetic example."""

import os
from datetime import date, timedelta

import pytest

from tests.server.test_phase9_live_cloud import check_live_plan
from tests.server.test_phase9_planning import history

pytestmark = pytest.mark.skipif(
    os.getenv("FRIDAY_RUN_CLOUD_TESTS") != "1", reason="consumes provider quota"
)


@pytest.mark.parametrize(
    "previous,revision,expected",
    [
        (
            "Plan my day in three sessions",
            "Actually, I can squeeze in a single block after lunch.",
            1,
        ),
        ("Plan my day", "On second thought, I'm completely booked today.", 0),
        (
            "Plan my day in one session",
            "Looks like I can stretch to two blocks after all.",
            2,
        ),
        (
            "Plan my week in five sessions",
            "My ceiling for the whole week is two sessions now.",
            2,
        ),
    ],
)
def test_live_revision(tmp_path, monkeypatch, previous, revision, expected):
    check_live_plan(tmp_path, monkeypatch, history(previous), revision, expected)


@pytest.mark.parametrize("previous,offset", [("Plan my week", 0), ("Plan tomorrow", 1)])
def test_inherited_horizon(tmp_path, monkeypatch, previous, offset):
    check_live_plan(
        tmp_path,
        monkeypatch,
        history(previous),
        "Actually, two blocks are all I can manage.",
        2,
        day=date.today() + timedelta(days=offset),
    )
