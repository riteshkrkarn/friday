from datetime import datetime, timezone

import pytest

from openjarvis.memory.personal import PersonalMemory
from openjarvis.memory.summaries import summary
from openjarvis.memory.timeline import correct


def test_rollups_only_rebuild_affected_windows(tmp_path):
    m = PersonalMemory(tmp_path / "m.db")
    now = datetime(2024, 2, 29, 12, tzinfo=timezone.utc).timestamp()
    key = m.save("I attended the hackathon", occurred=now, kind="event", shared=True)
    other = m.save("A private decision", occurred=now, kind="decision")
    m.save("I won", occurred=now + 86400, kind="event")
    before = summary(m, "2024-03")
    for period in ("2024-02-29", "2024-W09", "2024-02", "2024"):
        report = summary(m, period)
        assert report == summary(m, period)
        assert report["counts"]["decision"] == 1
        assert key in {r["id"] for r in report["highlights"]}
    assert summary(m, "2024", cloud=True) is None
    m.configure(cloud=True)
    assert summary(m, "2024", cloud=True)["counts"] == {"event": 1}
    correct(m, other, "New decision", effective=now + 10)
    assert before == summary(m, "2024-03")
    assert "private decision" not in str(summary(m, "2024"))
    assert "New decision" in str(summary(m, "2024-02"))
    with m.connect(write=True) as db:
        db.execute("DELETE FROM memories WHERE id=?", (key,))
    assert not summary(m, "2024-02", cloud=True)["highlights"]
    with pytest.raises(ValueError):
        summary(m, "2024-02-31")


def test_highlights_are_bounded_and_counts_grounded(tmp_path):
    m = PersonalMemory(tmp_path / "memory.db")
    for i in range(25):
        m.save(f"milestone {i}", occurred=i, kind="event")
    report = summary(m, "1970")
    assert report["counts"] == {"event": 25} and report["more"]
    assert len(report["highlights"]) == 8
    assert all(m.get(row["id"])["text"] == row["text"] for row in report["highlights"])
