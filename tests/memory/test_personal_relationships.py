import pytest

from openjarvis.memory.personal import PersonalMemory, Scope
from openjarvis.memory.relationships import associated, link, references


def test_distinct_people_scoped_links_and_cloud_boundaries(tmp_path):
    m = PersonalMemory(tmp_path / "db")
    a = m.save("Discussed ship dates", kind="event", shared=True)
    b = m.save("Keep the blue logo", kind="decision", shared=True)
    c = m.save("Medical appointment")
    p = link(m, a, name="Alex", relation="attended")
    link(m, b, entity=p)
    link(m, a, name="App", kind="project", item_id="abc")
    other = link(m, c, name="Alex")
    assert other != p and len(references(m, a)) == 2
    assert associated(m, "Who is Alex?", []) == ([], True)
    assert [r["id"] for r in associated(m, "", [], entity=other)[0]] == [c]
    m.configure(cloud=True)
    assert {r["id"] for r in associated(m, "Alex", [], cloud=True)[0]} == {a, b}
    assert {r["id"] for r in associated(m, "ship", [m.get(a)])[0]} == {a, b}
    private = Scope("local", "office")
    with pytest.raises(ValueError):
        link(m, m.save("Project", scope=private), entity=p, scope=private)
    assert associated(m, "", [], scope=private, entity=p)[0] == []


def test_one_hop_is_limited(tmp_path):
    m = PersonalMemory(tmp_path / "db")
    entity = link(m, m.save("Design"), name="Workshop", kind="event")
    for i in range(20):
        link(m, m.save(f"Update {i}"), entity=entity)
    assert len(associated(m, "Workshop", [], limit=100)[0]) == 12
