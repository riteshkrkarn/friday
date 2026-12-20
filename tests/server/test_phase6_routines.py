from fastapi.testclient import TestClient

from openjarvis.learning.repetition import track_chat_request
from tests.server.test_phase6_reports import ask
from tests.server.test_phase6_stores import friday


def test_retries_and_negation_do_not_train_a_routine(tmp_path):
    path = tmp_path / "items.db"
    track_chat_request("Do not show my morning brief", db_path=str(path))
    app, _ = friday(path)
    with TestClient(app) as c:
        for key in ("a", "a", "a", "b"):
            ask(c, "Show my morning brief", request_id=key)
        assert not c.get("/v1/repetitions/rules").json()["rules"]
        ask(c, "Show my morning brief", request_id="c")
        (rule,) = c.get("/v1/repetitions/rules").json()["rules"]
        assert rule["count"] == 3 and not rule["confirmed"]
        url = "/v1/repetitions/rules/" + rule["id"] + "/decide"
        accept = {"decision": "accept", "version": rule["created_at"]}
        first = c.post(url, json=accept).json()
        assert first["confirmed"] and c.post(url, json=accept).json() == first
        reject = {"decision": "reject", "version": first["decided_at"]}
        assert not c.post(url, json=reject).json()["confirmed"]
        assert c.post(url, json=accept).status_code == 409
        assert c.get("/v1/repetitions/rules").json()["rules"][0]["status"] == "rejected"
