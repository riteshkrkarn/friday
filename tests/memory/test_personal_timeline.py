import pytest

from openjarvis.memory.personal import PersonalMemory
from openjarvis.memory.relationships import associated, link
from openjarvis.memory.search import search
from openjarvis.memory.timeline import as_of_query, conflicts, correct


def test_correction_preserves_history_and_expires_old_evidence(tmp_path):
    m = PersonalMemory(tmp_path / "db")
    m.configure(cloud=True)
    old = m.save("My manager is Lee", occurred=1, learned=5, shared=True)
    link(m, old, name="Internship", kind="project")
    new = correct(m, old, "My manager is Priya", effective=10)
    assert m.get(new)["supersedes"] == old and m.get(old)["learned"] == 5
    assert [r["id"] for r in search(m, "manager", at=9)] == [old]
    assert [r["id"] for r in search(m, "manager", at=10)] == [new]
    assert not search(m, "manager", cloud=True)
    assert [r["id"] for r in associated(m, "Internship", [])[0]] == [new]
    assert [r["id"] for r in associated(m, "Internship", [], at=9)[0]] == [old]
    with pytest.raises(ValueError):
        correct(m, old, "Another")
    assert not conflicts(m, search(m, "manager"))
    m.save("My manager is Kim")
    assert conflicts(m, search(m, "Priya"))
    assert not conflicts(m, search(m, "manager", at=9), at=9)
    assert as_of_query("Who as of 1970-01-01?") == pytest.approx(86400)
