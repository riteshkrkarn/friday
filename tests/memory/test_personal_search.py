import httpx

from openjarvis.memory.personal import PersonalMemory, Scope
from openjarvis.memory.search import search


class Vectors:
    version = "fake-v1"

    def __init__(self):
        self.calls = []

    def embed(self, texts):
        self.calls.append(texts)
        return [[1, -1] for _ in texts]


def test_indexed_search_respects_scope_sharing_and_outages(tmp_path):
    m = PersonalMemory(tmp_path / "db")
    m.embedder = Vectors()
    m.save("I prefer labs", kind="preference")
    m.save("my manager is Robin", shared=True)
    m.save("Robin in a private lab", scope=Scope("local", "private"), shared=True)
    m.save("Robin candidate", confirmed=False)
    assert [r["text"] for r in search(m, "lab")] == ["I prefer labs"]
    assert not search(m, "Robin", cloud=True, semantic=True) and not m.embedder.calls
    m.configure(cloud=True, embeddings=True)
    assert not search(m, "lab", cloud=True)
    assert (
        search(m, "supervisor", cloud=True, semantic=True)[0]["text"]
        == "my manager is Robin"
    )
    assert m.embedder.calls == [["supervisor", "my manager is Robin"]]
    search(m, "boss", semantic=True)
    assert m.embedder.calls[-1] == ["boss"]
    m.embedder.embed = lambda _: (_ for _ in ()).throw(httpx.ReadTimeout("offline"))
    assert len(search(m, "Robin", cloud=True, semantic=True)) == 1
    assert not search(m, "supervisor", semantic=True)
    assert search(m, "", kind="preference")[0]["text"] == "I prefer labs"


def test_fts_updates_and_reopens(tmp_path):
    m = PersonalMemory(tmp_path / "personal.db")
    key = m.save("Old workshop")
    with m.connect(write=True) as db:
        db.execute("UPDATE memories SET text='New meeting' WHERE id=?", (key,))
    m = PersonalMemory(m.path)
    assert not search(m, 'old OR " --')
    assert search(m, "meetings")[0]["id"] == key
    with m.connect(write=True) as db:
        db.execute("DELETE FROM memories")
    assert not search(m, "meeting")


def test_sparse_vectors_survive_crowded_buckets_and_lexical_results(tmp_path):
    m = PersonalMemory(tmp_path / "db")
    m.configure(cloud=True, embeddings=True)
    m.embedder = Vectors()
    m.embedder.embed = lambda texts: [
        [1, 0] if "bike" in text or "cycle" in text else [0, 1] for text in texts
    ]
    key = m.save("My bike", shared=True)
    for i in range(160):
        m.save(f"Budget note {i}", shared=True)
    for _ in range(11):
        search(m, "notes", semantic=True)
    assert key in {r["id"] for r in search(m, "cycle budget", semantic=True, limit=5)}
