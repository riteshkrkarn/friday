"""Preview or import a local HackFind profile into Friday. Never starts a scheduler."""

from __future__ import annotations

import argparse
import json
import re
import sqlite3
from contextlib import closing
from datetime import datetime, timezone
from pathlib import Path

from filelock import Timeout

from friday.core.paths import get_config_dir
from friday.hackathons.automation import refresh_lock, schedule_status
from friday.hackathons.catalog import Catalog
from friday.hackathons.discovery import refresh
from friday.hackathons.models import Profile


def _readonly(path: Path) -> sqlite3.Connection:
    db = sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True)
    db.row_factory = sqlite3.Row
    return db


def _profiles(legacy: sqlite3.Connection) -> dict[str, Profile]:
    choices = legacy.execute(
        "SELECT COUNT(*) FROM hackathons WHERE status IS NOT 'new'"
    ).fetchone()[0]
    if choices:
        raise ValueError(
            f"Review {choices} HackFind choices before migration. "
            "This command only imports filters."
        )
    profiles = {}
    for row in legacy.execute("SELECT * FROM filter_profiles ORDER BY id"):
        name = row["name"]
        if not re.fullmatch(r"\w[\w .-]{0,79}", name) or name in profiles:
            raise ValueError("Resolve invalid or duplicate HackFind filter names.")
        if json.loads(row["tech_stack"]) or any(
            row[key] is not None
            for key in ("min_prize", "max_prize", "team_size_min", "team_size_max")
        ):
            raise ValueError(f"Filter {name!r} uses unsupported criteria.")
        profiles[name] = Profile(
            enabled=bool(row["active"]),
            modes=json.loads(row["modes"]),
            topics=json.loads(row["domains"]),
        )
    if not profiles:
        raise ValueError("No HackFind filters to migrate.")
    return profiles


def _backup(db: sqlite3.Connection, path: Path) -> None:
    with closing(sqlite3.connect(path)) as backup:
        db.backup(backup)
        if backup.execute("PRAGMA integrity_check").fetchone() != ("ok",):
            raise ValueError(f"Backup failed integrity check at {path}")


def migrate(source: Path, target: Path, *, apply: bool = False, runner=refresh) -> dict:
    """Stage both public feeds from scratch. Only publish complete results."""
    if source.resolve() == target.resolve() or (
        target.exists() and source.samefile(target)
    ):
        raise ValueError("Source and destination must be different databases.")
    with closing(_readonly(source)) as legacy:
        profiles = _profiles(legacy)
    with Catalog(":memory:") as staged:
        for name, profile in profiles.items():
            staged.save_profile(name, profile)
        report = runner(staged)
        if report["status"] != "ok":
            raise ValueError("Both feeds must refresh successfully before migration.")
        data = staged.browse(
            limit=sum(s["listing_count"] for s in staged.sources().values())
        )
        listings = {key: [] for key in data["sources"]}
        for event in data["events"]:
            for listing in event["listings"]:
                listings[listing.source].append(listing)
        if not all(listings.values()):
            raise ValueError("An empty feed cannot replace the saved catalog.")
        result = {
            "profiles": list(profiles),
            "listings": {key: len(rows) for key, rows in listings.items()},
            "matches": staged.browse(match="matched")["total"],
            "possible": staged.browse(match="possible")["total"],
            "applied": False,
        }
    if not apply:
        return result

    # No legacy scheduler, notification configuration or stale listings are copied.
    if schedule_status(str(target))["enabled"]:
        raise ValueError("Pause Friday's daily discovery before importing filters.")
    folder = (
        target.parent
        / "backups"
        / datetime.now(timezone.utc).strftime("hackfind-%Y%m%dT%H%M%S%fZ")
    )
    folder.mkdir(mode=0o700, parents=True, exist_ok=False)
    with closing(_readonly(source)) as legacy:
        legacy.execute("BEGIN")
        if _profiles(legacy) != profiles:
            raise ValueError("HackFind filters changed during refresh. Retry.")
        _backup(legacy, folder / "hackfind.db")
    if target.exists():
        with closing(_readonly(target)) as current:
            _backup(current, folder / "items.db")

    with Catalog(str(target)) as catalog, refresh_lock(catalog), catalog._conn as db:
        catalog.lock_for_selection()
        existing = catalog.profiles()
        for name, profile in profiles.items():
            if name in existing and existing[name] != profile:
                raise ValueError(f"Friday filter {name!r} has different settings.")
            db.execute(
                "INSERT OR IGNORE INTO hackathon_profiles VALUES (?, ?)",
                (name, profile.model_dump_json()),
            )
        for key, rows in listings.items():
            started = data["sources"][key]["last_attempt_at"]
            catalog.record_refresh(key, started, rows, None)
            if catalog.sources()[key]["last_attempt_at"] != started:
                raise ValueError("A newer refresh occurred during migration. Retry.")
    return {**result, "applied": True, "backup": str(folder)}


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path, help="Path to HackFind's hackfind.db")
    parser.add_argument(
        "--apply", action="store_true", help="Back up and import into Friday"
    )
    args = parser.parse_args()
    try:
        result = migrate(args.source, get_config_dir() / "items.db", apply=args.apply)
    except (ValueError, sqlite3.Error, OSError, Timeout) as exc:
        parser.error(str(exc))
    print(json.dumps(result, indent=2))


if __name__ == "__main__":
    main()
