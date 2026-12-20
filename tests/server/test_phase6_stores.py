from datetime import date, datetime
from unittest.mock import MagicMock

from fastapi.testclient import TestClient

from openjarvis.agents.native_openhands import NativeOpenHandsAgent
from openjarvis.core.config import JarvisConfig
from openjarvis.reminders.scheduler import DailyReminderScheduler
from openjarvis.server.app import create_app
from openjarvis.tools.item_tools import ItemStoreTool


def friday(path):
    cfg = JarvisConfig()
    cfg.capture.enabled = cfg.reminders.enabled = cfg.agent.context_from_memory = False
    engine = MagicMock(engine_id="mock")
    agent = NativeOpenHandsAgent(engine, "mock", tools=[ItemStoreTool(str(path))])
    return create_app(engine, "mock", agent=agent, config=cfg), engine


def test_today_prioritizes_active_work_without_changing_general_search(tmp_path):
    with TestClient(friday(tmp_path / "items.db")[0]) as c:
        for status, day in [("archived", 1), ("done", 2), ("in_progress", 3)]:
            c.post(
                "/v1/items",
                json={
                    "title": status,
                    "item_type": "task",
                    "status": status,
                    "due_date": f"2026-12-{day:02}",
                },
            ).raise_for_status()
        assert c.get("/v1/items").json()["count"] == 3
        view = c.get("/v1/items?today_view=true").json()
        assert [i["status"] for i in view["items"]] == ["in_progress", "done"]
        first = c.get("/v1/items?today_view=true&limit=1").json()
        assert first["items"][0]["status"] == "in_progress"


def test_each_app_shares_its_store_across_chat_today_brief_rules_and_reminders(
    tmp_path, monkeypatch
):
    path = tmp_path / "college.db"
    monkeypatch.setattr(
        "openjarvis.reminders.service._default_email_channel", lambda: None
    )
    monkeypatch.setattr(
        "openjarvis.reminders.service._default_telegram_channel", lambda: None
    )
    with (
        TestClient(friday(path)[0]) as c,
        TestClient(friday(tmp_path / "work.db")[0]) as other,
    ):
        for title in ("Lab", "Exam", "Read"):
            c.post(
                "/v1/items",
                json={
                    "title": title,
                    "item_type": "task",
                    "due_date": date.today().isoformat(),
                },
            ).raise_for_status()
        assert "Lab" in c.get("/v1/brief").json()["text"]
        assert "Lab" in c.get("/v1/reminders/preview").json()["body"]
        assert len(c.get("/v1/repetitions/rules").json()["rules"]) == 1
        response = c.post(
            "/v1/chat/completions",
            json={
                "model": "mock",
                "messages": [{"role": "user", "content": "List my tasks"}],
            },
        )
        assert "Lab" in response.text
        scheduler = DailyReminderScheduler(
            db_path=str(path), clock=lambda: datetime.now().replace(hour=15)
        )
        assert scheduler.check()
        assert c.get("/v1/reminders/notifications").json()["count"] == 1
        assert other.get("/v1/reminders/notifications").json()["count"] == 0
        assert not other.get("/v1/items").json()["items"]
        assert not other.get("/v1/repetitions/rules").json()["rules"]
        assert "Lab" not in other.get("/v1/brief").json()["text"]
