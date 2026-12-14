"""Item creation retries must be atomic and safe across requests."""

from concurrent.futures import ThreadPoolExecutor

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from openjarvis.server import item_routes
from openjarvis.tools.item_store import IdempotencyConflict, IdempotencyResultGone, ItemStore


def test_retries_survive_reopen_and_reject_changed_payload(tmp_path, monkeypatch):
    path = str(tmp_path / "items.db")
    monkeypatch.setattr(item_routes, "_open_store", lambda: ItemStore(path))
    app = FastAPI()
    app.include_router(item_routes.router)
    body = {"title": "Demo", "item_type": "task"}
    headers = {"Idempotency-Key": "request-123"}
    with TestClient(app) as client:
        first = client.post("/v1/items", json=body, headers=headers)
        retry = client.post("/v1/items", json=body, headers=headers)
        conflict = client.post(
            "/v1/items", json={**body, "title": "Other"}, headers=headers
        )
        distinct = client.post(
            "/v1/items", json=body, headers={"Idempotency-Key": "request-456"}
        )
        unkeyed = client.post("/v1/items", json=body)
    assert first.status_code == retry.status_code == distinct.status_code == 201
    assert first.json() == retry.json()
    assert conflict.status_code == 409
    assert distinct.json()["id"] != first.json()["id"]
    assert unkeyed.status_code == 201
    with ItemStore(path) as store:
        assert len(store.list_items()) == 3


def test_concurrent_retries_commit_one_item(tmp_path):
    path = str(tmp_path / "items.db")
    # Initialize the schema before starting competing connections.
    with ItemStore(path):
        pass

    def create():
        with ItemStore(path) as store:
            return store.add_item("Demo", "task", idempotency_key="same").id

    with ThreadPoolExecutor(max_workers=4) as pool:
        ids = list(pool.map(lambda _: create(), range(4)))
    assert len(set(ids)) == 1
    with ItemStore(path) as store:
        assert len(store.list_items()) == 1


def test_concurrent_chat_attempt_registration_leaves_one_action_owner(tmp_path):
    path = str(tmp_path / "items.db")
    with ItemStore(path):
        pass

    def register(attempt):
        with ItemStore(path) as store:
            return store.begin_chat_attempt("scope", attempt)

    with ThreadPoolExecutor(max_workers=4) as pool:
        retried = list(pool.map(register, ["a", "b", "c", "d"]))
    assert retried == [False, False, False, False]
    with ItemStore(path) as store:
        assert sum(store.mark_chat_action("scope", attempt) for attempt in ["a", "b", "c", "d"]) == 1
        assert store.begin_chat_attempt("scope", "later") is True


def test_replacement_attempt_blocks_old_attempt_before_action(tmp_path):
    path = str(tmp_path / "items.db")
    with ItemStore(path) as store:
        assert store.begin_chat_attempt("scope", "first") is False
        assert store.begin_chat_attempt("scope", "replacement") is False
        assert store.mark_chat_action("scope", "first") is False
        assert store.mark_chat_action("scope", "replacement") is True
        assert store.begin_chat_attempt("scope", "another") is True


def test_superseded_attempt_cannot_start_another_action_after_a_retry(tmp_path):
    path = str(tmp_path / "items.db")
    with ItemStore(path) as store:
        store.begin_chat_attempt("scope", "first")
        assert store.mark_chat_action("scope", "first")
        saved = store.add_item(
            "First", "task", idempotency_key="first-key",
            request_scope="scope", request_attempt="first",
        )
        assert store.begin_chat_attempt("scope", "retry") is True
        assert not store.mark_chat_action("scope", "first")
        with pytest.raises(IdempotencyConflict):
            store.add_item(
                "Second", "task", idempotency_key="second-key",
                request_scope="scope", request_attempt="first",
            )
        reused = store.add_item(
            "First", "task", idempotency_key="first-key",
            request_scope="scope", request_attempt="retry",
        )
        assert reused.id == saved.id
        assert [item.title for item in store.list_items()] == ["First"]


def test_retry_of_deleted_item_does_not_create_it_again(tmp_path):
    path = str(tmp_path / "items.db")
    with ItemStore(path) as store:
        first = store.add_item("Demo", "task", idempotency_key="same")
        assert store.delete_item(first.id)
    with ItemStore(path) as store:
        with pytest.raises(IdempotencyResultGone):
            store.add_item("Demo", "task", idempotency_key="same")
        assert store.list_items() == []
