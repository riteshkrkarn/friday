"""Exercise the one-time local filter transfer without the legacy app or network."""

import sqlite3
from contextlib import closing
from pathlib import Path

import pytest
from scripts.migrate_hackfind import migrate
from tests.hackathons.test_discovery import Feeds

from friday.hackathons.automation import schedule_status
from friday.hackathons.catalog import Catalog
from friday.hackathons.models import Profile
from friday.tools.item_store import ItemStore


@pytest.fixture
def legacy(tmp_path):
    path = tmp_path / "legacy.db"
    with closing(sqlite3.connect(path)) as db:
        db.executescript("""
            CREATE TABLE hackathons(status TEXT);
            INSERT INTO hackathons VALUES ('new');
            CREATE TABLE filter_profiles(
                id INTEGER PRIMARY KEY, name TEXT, active INTEGER, tech_stack TEXT,
                modes TEXT, domains TEXT, min_prize INTEGER, max_prize INTEGER,
                team_size_min INTEGER, team_size_max INTEGER
            );
            INSERT INTO filter_profiles VALUES
                (1, 'Local builds', 1, '[]', '["in_person"]', '["ai", "development"]',
                 NULL, NULL, NULL, NULL);
        """)
    return path


def test_preview_backup_import_and_repeat(legacy, tmp_path):
    target = tmp_path / "items.db"
    runner = Feeds().sync
    original = legacy.read_bytes()
    preview = migrate(legacy, target, runner=runner)
    assert not preview["applied"] and preview["matches"] == preview["possible"] == 1
    assert not target.exists()
    with ItemStore(str(target)) as items:
        item = items.add_item("Already tracking", "hackathon")
    result = migrate(legacy, target, apply=True, runner=runner)
    backups = Path(result["backup"])
    for filename, table in [("hackfind.db", "filter_profiles"), ("items.db", "items")]:
        with closing(sqlite3.connect(backups / filename)) as restored:
            assert restored.execute("PRAGMA integrity_check").fetchone() == ("ok",)
            assert restored.execute(f"SELECT count(*) FROM {table}").fetchone() == (1,)
            assert not restored.execute(
                "SELECT 1 FROM sqlite_master WHERE name='hackathon_profiles'"
            ).fetchone()
    again = migrate(legacy, target, apply=True, runner=runner)
    assert again["backup"] != result["backup"]
    with Catalog(str(target)) as catalog:
        assert catalog.list_items() == [item]
        assert catalog.profiles() == {
            "Local builds": Profile(modes=["in_person"], topics=["ai", "development"])
        }
        assert catalog.browse()["total"] == 4
        assert catalog.browse(match="matched")["total"] == 1
    assert legacy.read_bytes() == original
    assert not schedule_status(str(target))["enabled"]


@pytest.mark.parametrize("status", ["interested", "joined", "ignored"])
def test_recheck_new_choices_before_writing(legacy, tmp_path, status):
    target = tmp_path / "items.db"

    def change_during_fetch(staging):
        with closing(sqlite3.connect(legacy)) as db, db:
            db.execute("UPDATE hackathons SET status=?", (status,))
        return Feeds().sync(staging)

    with pytest.raises(ValueError, match="choices"):
        migrate(legacy, target, apply=True, runner=change_during_fetch)
    assert not target.exists()


def test_refuse_incomplete_feeds_conflicting_filters_and_lossy_conversion(
    legacy, tmp_path
):
    target = tmp_path / "items.db"
    feeds = Feeds()
    feeds.timeout = True
    with pytest.raises(ValueError, match="Both feeds"):
        migrate(legacy, target, apply=True, runner=feeds.sync)
    assert not target.exists()
    feeds.timeout = False
    with Catalog(str(target)) as catalog:
        catalog.save_profile("Local builds", Profile(modes=["hybrid"]))
        with pytest.raises(ValueError, match="different settings"):
            migrate(legacy, target, apply=True, runner=feeds.sync)
        assert catalog.profiles()["Local builds"].modes == ["hybrid"]
        assert catalog.browse()["total"] == 0
    with closing(sqlite3.connect(legacy)) as db, db:
        db.execute("UPDATE filter_profiles SET min_prize=500")
    with pytest.raises(ValueError, match="unsupported"):
        migrate(legacy, target, apply=True, runner=feeds.sync)


def test_failed_second_feed_write_rolls_back_profile_and_first_feed(legacy, tmp_path):
    target = tmp_path / "items.db"
    with Catalog(str(target)) as catalog:
        catalog._conn.execute("""
            CREATE TRIGGER fail_second BEFORE INSERT ON hackathon_sources
            WHEN NEW.source='devfolio' BEGIN SELECT RAISE(ABORT, 'failed'); END
        """)
        with pytest.raises(sqlite3.IntegrityError):
            migrate(legacy, target, apply=True, runner=Feeds().sync)
        assert not catalog.profiles()
        assert not catalog.browse()["total"]
        assert not catalog.sources()["devpost"]["last_success_at"]
