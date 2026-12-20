from concurrent.futures import ThreadPoolExecutor

from fastapi import FastAPI
from fastapi.testclient import TestClient

from openjarvis.server import item_routes
from openjarvis.tools.item_store import ItemStore


def test_change_retries_do_not_overwrite_intervening_edits(tmp_path, monkeypatch):
    path = str(tmp_path / "items.db")
    monkeypatch.setattr(item_routes, "_open_store", lambda: ItemStore(path))
    app = FastAPI()
    app.include_router(item_routes.router)
    with TestClient(app) as client:
        task = client.post(
            "/v1/items", json={"title": "Lab", "item_type": "task"}
        ).json()
        url = "/v1/items/" + task["id"]
        key = {"Idempotency-Key": "done", "If-Match": '"' + task["updated_at"] + '"'}
        patch = {"status": "done"}
        first = client.patch(url, headers=key, json=patch)
        assert first.status_code == 200
        assert first.json() == client.patch(url, headers=key, json=patch).json()
        assert (
            client.patch(url, headers=key, json={"status": "archived"}).status_code
            == 409
        )
        assert client.delete(url, headers=key).status_code == 409
        assert (
            client.delete(url, headers={"If-Match": task["updated_at"]}).status_code
            == 409
        )
        assert client.patch(url, json={"status": None}).status_code == 400
        assert client.patch(url, json={"status": "open"}).status_code == 200
        assert client.patch(url, headers=key, json=patch).status_code == 409
        assert client.get(url).json()["status"] == "open"
        for _ in range(2):
            assert client.delete(url, headers={"Idempotency-Key": "delete"}).json() == {
                "deleted": task["id"]
            }
        assert client.get(url).status_code == 404


def test_concurrent_edits_share_one_receipt(tmp_path):
    path = str(tmp_path / "items.db")
    with ItemStore(path) as store:
        item = store.add_item("Project", "project")

    def modify(_):
        with ItemStore(path) as store:
            return store.change_once(
                item.id, {"status": "done"}, key="same", version=item.updated_at
            )

    with ThreadPoolExecutor(4) as pool:
        rows = list(pool.map(modify, range(4)))
    assert len({row.updated_at for row in rows}) == 1
    assert all(r.needs_update for r in rows)
