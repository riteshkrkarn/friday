import json
import time

import pytest

from openjarvis.memory.personal import PersonalMemory, Scope


def test_import_is_atomic_private_and_restart_safe(tmp_path):
    old = tmp_path / "facts.jsonl"
    line = json.dumps(
        dict(text="I prefer tea", trust="trusted", source="chat", created_at=123)
    )
    old.write_text(line + "\nbroken")
    memory = PersonalMemory(tmp_path / "personal.db")
    with pytest.raises(ValueError):
        memory.migrate(old)
    with memory.connect() as db:
        assert not db.execute("SELECT * FROM memories").fetchall()
    original = (
        line
        + '\n{"text":"guess","trust":"auto"}\n{"text":"blocked","trust":"untrusted"}'
    )
    old.write_text(original)
    assert memory.migrate(old) == 2
    key = memory.save("I prefer TEA", shared=True)
    memory = PersonalMemory(memory.path)
    assert memory.migrate(old) == 0
    assert old.read_text() == original
    row = memory.get(key)
    assert row["confirmed"] and not row["shared"] and row["learned"] == 123
    assert {s["source"] for s in row["sources"]} == {"chat", "manual"}
    with memory.connect() as db:
        assert (
            db.execute("SELECT count(*) FROM memories WHERE confirmed=0").fetchone()[0]
            == 1
        )


def test_scopes_and_retention(tmp_path):
    m = PersonalMemory(tmp_path / "history.db", "student")
    private = Scope("student", "internship", "chat")
    key = m.save("No calls before 9", kind="preference", learned=1, scope=private)
    assert key != m.save("No calls before 9")
    assert not m.get(key) and not m.get(key, Scope("student", "internship"))
    with pytest.raises(ValueError):
        m.get(key, Scope("other"))
    assert not PersonalMemory(m.path, "other").get(key)
    temp = m.save("maybe", confirmed=False, shared=True)
    assert not m.get(temp)["shared"]
    with m.connect(write=True) as db:
        db.execute("UPDATE memories SET expires=? WHERE id=?", (time.time() - 1, temp))
    assert not PersonalMemory(m.path, "student").get(temp)
    assert m.get(key, private)["expires"] is None
