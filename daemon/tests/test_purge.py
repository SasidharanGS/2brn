import os
import time
from datetime import UTC, datetime, timedelta
from pathlib import Path

import aiosqlite
import pytest

from brn_daemon.db import get_brn_home, get_db_backup_path, get_db_path, init_db
from brn_daemon.main import _purge_job
from brn_daemon.purge import (
    forget_old_screenshots,
    purge_old_captures,
    sweep_orphaned_screenshots,
)


async def test_purge_removes_old_screenshots(tmp_home):
    await init_db()
    screenshots_dir = get_brn_home() / "screenshots" / "2026" / "06" / "01"
    screenshots_dir.mkdir(parents=True, exist_ok=True)

    old_file = screenshots_dir / "old.jpg"
    old_file.write_bytes(b"fake")
    new_file = screenshots_dir / "new.jpg"
    new_file.write_bytes(b"fake")
    _age(old_file, new_file)

    old_date = (datetime.now(UTC) - timedelta(days=200)).isoformat()
    new_date = datetime.now(UTC).isoformat()

    async with aiosqlite.connect(get_db_path()) as conn:
        await conn.execute(
            "INSERT INTO captures (captured_at, trigger, file_path) VALUES (?, 'heartbeat', ?)",
            (old_date, str(old_file)),
        )
        await conn.execute(
            "INSERT INTO captures (captured_at, trigger, file_path) VALUES (?, 'heartbeat', ?)",
            (new_date, str(new_file)),
        )
        await conn.commit()

    await purge_old_captures(months=6)
    await sweep_orphaned_screenshots()

    assert not old_file.exists()
    assert new_file.exists()

    async with aiosqlite.connect(get_db_path()) as conn:
        cur = await conn.execute("SELECT COUNT(*) FROM captures")
        count = (await cur.fetchone())[0]
    assert count == 1


def _age(*files: Path) -> None:
    """Past the hour in which the sweep leaves a file alone."""
    stale = time.time() - 7200
    for f in files:
        os.utime(f, (stale, stale))


async def _add_capture(file_path: str, *, days_ago: int = 0) -> None:
    captured_at = (datetime.now(UTC) - timedelta(days=days_ago)).isoformat()
    async with aiosqlite.connect(get_db_path()) as conn:
        await conn.execute(
            "INSERT INTO captures (captured_at, trigger, file_path) VALUES (?, 'heartbeat', ?)",
            (captured_at, file_path),
        )
        await conn.commit()


def _screenshot(name: str) -> Path:
    path = get_brn_home() / "screenshots" / "2026" / "06" / "01" / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(b"fake")
    _age(path)
    return path


async def test_a_shared_screenshot_goes_with_its_last_capture(tmp_home):
    await init_db()
    shared = _screenshot("shared.jpg")
    await _add_capture(str(shared), days_ago=200)
    await _add_capture(str(shared), days_ago=100)

    assert await purge_old_captures(months=6) == 1
    assert await sweep_orphaned_screenshots() == 0
    assert shared.exists()  # the newer capture still uses it

    assert await purge_old_captures(months=2) == 1
    assert await sweep_orphaned_screenshots() == 1
    assert not shared.exists()


@pytest.mark.parametrize(
    "stored",
    [
        "/Users/someone/.2brn/screenshots/2026/06/01/a.jpg",
        r"C:\Users\someone\.2brn\screenshots\2026\06\01\a.jpg",
        "screenshots/2026/06/01/a.jpg",
    ],
)
async def test_the_sweep_keeps_screenshots_captured_in_another_data_folder(tmp_home, stored):
    await init_db()
    shot, orphan = _screenshot("a.jpg"), _screenshot("orphan.jpg")
    await _add_capture(stored)

    assert await sweep_orphaned_screenshots() == 1
    assert shot.exists() and not orphan.exists()


@pytest.mark.parametrize(("in_row", "on_disk"), [("a.jpg", "a.jpg.enc"), ("a.jpg.enc", "a.jpg")])
async def test_the_sweep_keeps_a_screenshot_whose_row_is_not_updated_yet(tmp_home, in_row, on_disk):
    """Turning encryption on or off renames the files first and updates the rows last."""
    await init_db()
    shot = _screenshot(on_disk)
    await _add_capture(str(shot.with_name(in_row)))

    assert await sweep_orphaned_screenshots() == 0
    assert shot.exists()

    _screenshot(in_row)  # the row's own file is there after all: the other form is debris
    assert await sweep_orphaned_screenshots() == 1
    assert not shot.exists()


async def test_purge_handles_missing_file_gracefully(tmp_home):
    await init_db()
    old_date = (datetime.now(UTC) - timedelta(days=200)).isoformat()
    async with aiosqlite.connect(get_db_path()) as conn:
        await conn.execute(
            "INSERT INTO captures (captured_at, trigger, file_path) VALUES (?, 'heartbeat', ?)",
            (old_date, "/nonexistent/path.jpg"),
        )
        await conn.commit()
    # Should not raise even though file doesn't exist
    await purge_old_captures(months=6)


async def test_purge_handles_more_than_999_captures(tmp_home, db):
    """Purge must not fail when capture count exceeds SQLite's 999-variable limit."""
    from datetime import datetime, timedelta

    import aiosqlite

    from brn_daemon.db import get_db_path
    from brn_daemon.purge import purge_old_captures

    cutoff = datetime.now(UTC) - timedelta(days=400)

    async with aiosqlite.connect(get_db_path()) as conn:
        for i in range(1001):
            ts = (cutoff - timedelta(days=i)).strftime("%Y-%m-%dT%H:%M:%S.%f")
            await conn.execute(
                "INSERT INTO captures (captured_at, app_name, window_title, file_path, ocr_text) "
                "VALUES (?, 'App', 'Win', NULL, '')",
                (ts,),
            )
        await conn.commit()

    purged = await purge_old_captures(months=12)
    assert purged == 1001


async def test_purge_returns_row_count_not_file_count(tmp_home, db):
    """purge_old_captures must return number of DB rows deleted, not files."""
    from datetime import datetime, timedelta

    import aiosqlite

    from brn_daemon.db import get_db_path
    from brn_daemon.purge import purge_old_captures

    old_ts = (datetime.now(UTC) - timedelta(days=400)).strftime("%Y-%m-%dT%H:%M:%S.%f")

    async with aiosqlite.connect(get_db_path()) as conn:
        await conn.execute(
            "INSERT INTO captures (captured_at, app_name, window_title, file_path, ocr_text) "
            "VALUES (?, 'App', 'Win', NULL, '')",
            (old_ts,),
        )
        await conn.commit()

    purged = await purge_old_captures(months=12)
    assert purged == 1


# ── sweep_orphaned_screenshots ───────────────────────────────────────────────


async def test_sweep_deletes_only_old_unreferenced_screenshot_files(tmp_home):
    import os
    import time as _time

    from brn_daemon.purge import sweep_orphaned_screenshots

    await init_db()
    shots = get_brn_home() / "screenshots" / "2026" / "06" / "01"
    shots.mkdir(parents=True, exist_ok=True)

    referenced = shots / "kept.jpg"
    referenced.write_bytes(b"fake")
    old_orphan = shots / "orphan.jpg"
    old_orphan.write_bytes(b"fake")
    old_orphan_enc = shots / "orphan.jpg.enc"
    old_orphan_enc.write_bytes(b"fake")
    fresh_orphan = shots / "inflight.jpg"
    fresh_orphan.write_bytes(b"fake")
    not_a_screenshot = shots / "notes.txt"
    not_a_screenshot.write_bytes(b"keep me")

    # Age everything except the fresh orphan past the safety window
    stale = _time.time() - 7200
    for p in (referenced, old_orphan, old_orphan_enc, not_a_screenshot):
        os.utime(p, (stale, stale))

    async with aiosqlite.connect(get_db_path()) as conn:
        await conn.execute(
            "INSERT INTO captures (captured_at, trigger, file_path) VALUES (?, 'heartbeat', ?)",
            (datetime.now(UTC).isoformat(), str(referenced)),
        )
        await conn.commit()

    deleted = await sweep_orphaned_screenshots(min_age_seconds=3600)

    assert deleted == 2
    assert referenced.exists()  # in the DB → kept
    assert not old_orphan.exists()  # old + unreferenced → swept
    assert not old_orphan_enc.exists()  # encrypted orphan → swept
    assert fresh_orphan.exists()  # too young → kept (in-flight safety)
    assert not_a_screenshot.exists()  # wrong suffix → never touched


async def test_sweep_handles_missing_screenshots_dir(tmp_home):
    from brn_daemon.purge import sweep_orphaned_screenshots

    await init_db()
    assert await sweep_orphaned_screenshots() == 0


@pytest.mark.parametrize(("age_days", "kept"), [(6, True), (8, False)])
async def test_the_daily_purge_deletes_a_week_old_database_backup(tmp_home, age_days, kept):
    await init_db()
    backup = get_db_backup_path()
    backup.write_bytes(b"backup")
    old_index = tmp_home / "chroma"  # the backup's own search index
    (old_index / "segment").mkdir(parents=True)
    made_at = time.time() - age_days * 24 * 3600
    os.utime(backup, (made_at, made_at))

    await _purge_job()

    assert backup.exists() is kept
    assert old_index.exists() is kept


async def _rows() -> list[tuple]:
    async with aiosqlite.connect(get_db_path()) as conn:
        return list(
            await (await conn.execute("SELECT file_path FROM captures ORDER BY id")).fetchall()
        )


async def test_screenshots_can_go_before_the_rest_of_their_captures(tmp_home):
    await init_db()
    old, shared, new = _screenshot("old.jpg"), _screenshot("shared.jpg"), _screenshot("new.jpg")
    await _add_capture(str(old), days_ago=100)
    await _add_capture(str(shared), days_ago=100)
    await _add_capture(str(shared), days_ago=1)
    await _add_capture(str(new))

    await forget_old_screenshots(months=3)
    await sweep_orphaned_screenshots()

    assert await _rows() == [(None,), (None,), (str(shared),), (str(new),)]
    assert [p.exists() for p in (old, shared, new)] == [False, True, True]
