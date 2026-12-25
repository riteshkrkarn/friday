"""Scope the server's product help without changing permissions or retry identity."""

import pytest

from friday.server.capabilities import (
    capability_instructions,
    capability_snapshot,
    describe_workflows,
)
from tests.server.test_phase12_catalog import ParcelLookup, app_with


@pytest.fixture(autouse=True)
def fresh_profile(tmp_path, monkeypatch):
    monkeypatch.setenv("OPENJARVIS_HOME", str(tmp_path))


def test_optional_directory_keeps_the_runtime_rules():
    app, _, _ = app_with(ParcelLookup(), supports_native_tools=True)
    snapshot = capability_snapshot(app)
    full = capability_instructions(snapshot)
    short = capability_instructions(snapshot, include_directory=False)
    assert describe_workflows(snapshot, include_tools=False) in full
    assert "Product features accessible elsewhere" in full
    assert "Product features accessible elsewhere" not in short
    assert "Elsewhere in Friday" not in short
    assert short == (
        full[: full.index("**")]
        + full[full.index("A reminder preview") : full.index("Product features")]
        + full[full.index("Connected sources, email") :]
    )
    for rule in (
        "credentials or permission",
        "Use only the current tool list",
        "A reminder preview sends nothing",
        "do not claim they are connected without evidence",
        "unless its tool result confirms success",
    ):
        assert rule in short


def test_non_native_and_retry_descriptions_stay_complete():
    app, _, _ = app_with(ParcelLookup(), supports_native_tools=True)
    snapshot = capability_snapshot(app)
    stable = {key: value for key, value in snapshot.items() if key != "workflows"}
    for description in (stable, {**snapshot, "agent": "custom"}):
        full = capability_instructions(description)
        assert "dispatch_board" in full
        assert "Product features accessible elsewhere" in full
        assert capability_instructions(description, include_directory=False) == full
