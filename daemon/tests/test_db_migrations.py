"""Versioned schema migrations (PRAGMA user_version)."""

import aiosqlite
import pytest

from brn_daemon import db
from brn_daemon.db import (
    SCHEMA_VERSION,
    NewerDatabaseError,
    default_excluded_apps,
    get_db_backup_path,
    get_db_path,
    init_db,
)

# A pre-versioning database as an early release left it: captures without
# monitor_index, activities with ended_at and no ON DELETE CASCADE (and no
# app_name_override), shared_notes without client_id, timestamps stored with a
# +00:00 suffix, and none of the tables added later (plugins, blog_posts, ...).
OLD_SCHEMA = """
    CREATE TABLE captures (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        captured_at DATETIME NOT NULL,
        app_name TEXT,
        window_title TEXT,
        file_path TEXT,
        ocr_text TEXT,
        phash TEXT,
        trigger TEXT CHECK(trigger IN ('heartbeat', 'change'))
    );
    CREATE TABLE activities (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        capture_id INTEGER REFERENCES captures(id),
        started_at DATETIME NOT NULL,
        ended_at DATETIME,
        summary TEXT,
        tags TEXT,
        chroma_id TEXT,
        task_category TEXT CHECK(task_category IN (
            'work','research','play','learning',
            'communication','creative','admin','other'
        )),
        task_category_confidence REAL,
        productivity_state TEXT CHECK(productivity_state IN (
            'productive','focused','chilling','procrastinating',
            'distracted','in-meeting','idle'
        )),
        productivity_confidence REAL,
        category_overridden_by_user INTEGER DEFAULT 0
    );
    CREATE TABLE journals (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        date DATE NOT NULL UNIQUE,
        content TEXT,
        generated_at DATETIME,
        edited_by_user INTEGER DEFAULT 0
    );
    CREATE TABLE shared_notes (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        title TEXT,
        text TEXT NOT NULL,
        source_url TEXT,
        tags TEXT,
        source TEXT NOT NULL DEFAULT 'mobile-share',
        chroma_id TEXT,
        embedded INTEGER NOT NULL DEFAULT 0,
        created_at DATETIME NOT NULL
    );
    INSERT INTO captures (captured_at, app_name, trigger)
        VALUES ('2026-01-05T09:00:00+00:00', 'Editor', 'heartbeat');
    INSERT INTO activities (capture_id, started_at, ended_at, summary, task_category)
        VALUES (1, '2026-01-05T09:00:00+00:00', NULL, 'wrote code', 'work');
    INSERT INTO journals (date, content) VALUES ('2026-01-05', 'A good day');
    INSERT INTO shared_notes (text, created_at) VALUES ('remember this', '2026-01-05T10:00:00');
"""


def _use_migrations(patch: pytest.MonkeyPatch, migrations: list) -> None:
    """Make init_db() behave like the 2brn release whose migrations these are."""
    patch.setattr(db, "MIGRATIONS", migrations)
    patch.setattr(db, "SCHEMA_VERSION", len(migrations))


async def _user_version(conn: aiosqlite.Connection) -> int:
    cur = await conn.execute("PRAGMA user_version")
    return (await cur.fetchone())[0]


async def _schema(conn: aiosqlite.Connection) -> dict:
    """Columns, foreign keys and indexes of every table — independent of DDL text."""
    cur = await conn.execute(
        "SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'"
    )
    schema = {}
    for (table,) in await cur.fetchall():
        cols = await (await conn.execute(f"PRAGMA table_info({table})")).fetchall()
        fks = await (await conn.execute(f"PRAGMA foreign_key_list({table})")).fetchall()
        idx = await (await conn.execute(
            "SELECT name FROM sqlite_master WHERE type='index' AND tbl_name=? "
            "AND name NOT LIKE 'sqlite_%'", (table,)
        )).fetchall()
        schema[table] = (
            [c[1:] for c in cols],  # name, type, notnull, default, pk
            sorted((f[2], f[3], f[4], f[6]) for f in fks),  # table, from, to, on_delete
            sorted(i[0] for i in idx),
        )
    return schema


async def _fresh_schema(tmp_path, monkeypatch) -> dict:
    monkeypatch.setenv("BRN_HOME", str(tmp_path / "fresh"))
    await init_db()
    async with aiosqlite.connect(get_db_path()) as conn:
        return await _schema(conn)


async def test_fresh_db_is_stamped_with_latest_version(tmp_home):
    await init_db()
    async with aiosqlite.connect(get_db_path()) as conn:
        assert await _user_version(conn) == SCHEMA_VERSION


async def test_old_schema_db_migrates_to_latest_and_keeps_data(tmp_path, monkeypatch):
    expected = await _fresh_schema(tmp_path, monkeypatch)

    monkeypatch.setenv("BRN_HOME", str(tmp_path / "old"))
    get_db_path().parent.mkdir(parents=True)
    async with aiosqlite.connect(get_db_path()) as conn:
        await conn.executescript(OLD_SCHEMA)

    await init_db()

    async with aiosqlite.connect(get_db_path()) as conn:
        assert await _user_version(conn) == SCHEMA_VERSION
        assert await _schema(conn) == expected

        cur = await conn.execute(
            "SELECT captured_at, app_name, monitor_index, monitor_name FROM captures"
        )
        assert await cur.fetchall() == [("2026-01-05T09:00:00", "Editor", None, None)]
        cur = await conn.execute(
            "SELECT capture_id, started_at, summary, task_category, app_name_override "
            "FROM activities"
        )
        assert await cur.fetchall() == [(1, "2026-01-05T09:00:00", "wrote code", "work", None)]
        cur = await conn.execute("SELECT date, content FROM journals")
        assert await cur.fetchall() == [("2026-01-05", "A good day")]
        cur = await conn.execute("SELECT text, client_id FROM shared_notes")
        assert await cur.fetchall() == [("remember this", None)]

        # The rebuilt activities table now cascades from captures.
        await conn.execute("PRAGMA foreign_keys = ON")
        await conn.execute("DELETE FROM captures")
        cur = await conn.execute("SELECT COUNT(*) FROM activities")
        assert (await cur.fetchone())[0] == 0


async def test_unversioned_current_schema_db_is_adopted(tmp_path, monkeypatch):
    """A DB from just before versioning (the v1 schema, user_version 0)."""
    expected = await _fresh_schema(tmp_path, monkeypatch)

    monkeypatch.setenv("BRN_HOME", str(tmp_path / "current"))
    await init_db()
    async with aiosqlite.connect(get_db_path()) as conn:
        await conn.execute("ALTER TABLE captures DROP COLUMN classify_failed")  # undo v6
        await conn.execute("DROP TABLE chat_messages")  # undo v3
        await conn.execute("DROP TABLE chat_conversations")
        await conn.execute("ALTER TABLE captures DROP COLUMN monitor_name")  # undo v2
        await conn.execute("PRAGMA user_version = 0")
        await conn.execute(
            "INSERT INTO captures (captured_at, app_name, monitor_index) "
            "VALUES ('2026-11-01T08:00:00', 'Browser', 2)"
        )
        await conn.commit()

    await init_db()

    async with aiosqlite.connect(get_db_path()) as conn:
        assert await _user_version(conn) == SCHEMA_VERSION
        assert await _schema(conn) == expected
        cur = await conn.execute("SELECT app_name, monitor_index, monitor_name FROM captures")
        assert await cur.fetchall() == [("Browser", 2, None)]


async def test_init_db_twice_is_a_noop(tmp_home):
    await init_db()
    async with aiosqlite.connect(get_db_path()) as conn:
        before = await (await conn.execute("SELECT type, name, sql FROM sqlite_master")).fetchall()

    await init_db()

    async with aiosqlite.connect(get_db_path()) as conn:
        after = await (await conn.execute("SELECT type, name, sql FROM sqlite_master")).fetchall()
        assert await _user_version(conn) == SCHEMA_VERSION
    assert after == before


async def test_only_pending_migrations_run(tmp_home, monkeypatch):
    calls = []

    async def _v_next(conn: aiosqlite.Connection) -> None:
        calls.append(1)
        await conn.execute("ALTER TABLE journals ADD COLUMN mood TEXT")

    await init_db()  # database at SCHEMA_VERSION
    _use_migrations(monkeypatch, [*db.MIGRATIONS, _v_next])

    await init_db()
    await init_db()

    assert calls == [1]
    async with aiosqlite.connect(get_db_path()) as conn:
        assert await _user_version(conn) == SCHEMA_VERSION + 1
        cur = await conn.execute("SELECT 1 FROM pragma_table_info('journals') WHERE name='mood'")
        assert await cur.fetchone() is not None


async def test_v1_db_gains_a_null_monitor_name(tmp_home):
    """A database at version 1 gets captures.monitor_name; its captures keep NULL."""
    await init_db()
    async with aiosqlite.connect(get_db_path()) as conn:
        await conn.execute("ALTER TABLE captures DROP COLUMN classify_failed")  # undo v6
        await conn.execute("DROP TABLE chat_messages")  # undo v3
        await conn.execute("DROP TABLE chat_conversations")
        await conn.execute("ALTER TABLE captures DROP COLUMN monitor_name")
        await conn.execute("PRAGMA user_version = 1")
        await conn.execute(
            "INSERT INTO captures (captured_at, app_name, monitor_index) "
            "VALUES ('2026-11-01T08:00:00', 'Browser', 2)"
        )
        await conn.commit()

    await init_db()

    async with aiosqlite.connect(get_db_path()) as conn:
        assert await _user_version(conn) == SCHEMA_VERSION
        cur = await conn.execute("SELECT app_name, monitor_index, monitor_name FROM captures")
        assert await cur.fetchall() == [("Browser", 2, None)]


async def test_v2_db_gains_the_chat_tables(tmp_home):
    """A database at version 2 gets the chat history tables (#373), empty."""
    await init_db()
    async with aiosqlite.connect(get_db_path()) as conn:
        await conn.execute("ALTER TABLE captures DROP COLUMN classify_failed")  # undo v6
        await conn.execute("DROP TABLE chat_messages")
        await conn.execute("DROP TABLE chat_conversations")
        await conn.execute("PRAGMA user_version = 2")
        await conn.commit()

    await init_db()

    async with aiosqlite.connect(get_db_path()) as conn:
        assert await _user_version(conn) == SCHEMA_VERSION
        cur = await conn.execute("SELECT COUNT(*) FROM chat_conversations")
        assert (await cur.fetchone())[0] == 0


@pytest.mark.parametrize("version", range(1, SCHEMA_VERSION))
async def test_every_released_version_upgrades_and_is_backed_up_first(tmp_path, monkeypatch, version):
    expected = await _fresh_schema(tmp_path, monkeypatch)

    monkeypatch.setenv("BRN_HOME", str(tmp_path / "old"))
    with monkeypatch.context() as patch:
        _use_migrations(patch, db.MIGRATIONS[:version])
        await init_db()
    async with aiosqlite.connect(get_db_path()) as conn:
        assert await _user_version(conn) == version
        old_schema = await _schema(conn)
        await conn.execute(
            "INSERT INTO captures (captured_at, app_name) VALUES ('2026-11-01T08:00:00', 'Browser')"
        )
        await conn.commit()
    get_db_backup_path().write_bytes(b"the backup from an earlier upgrade")

    await init_db()

    for path, stamp, schema in (
        (get_db_path(), SCHEMA_VERSION, expected),
        (get_db_backup_path(), version, old_schema),
    ):
        async with aiosqlite.connect(path) as conn:
            assert await _user_version(conn) == stamp
            assert await _schema(conn) == schema
            cur = await conn.execute("SELECT app_name FROM captures")
            assert await cur.fetchall() == [("Browser",)]


async def _interrupted_step(conn: aiosqlite.Connection) -> None:
    """Changes the schema in every way a migration does, then stops half-way."""
    await conn.executescript("CREATE TABLE half_done (id INTEGER); DROP TABLE journals;")
    await conn.execute("ALTER TABLE captures ADD COLUMN half_done TEXT")
    await conn.commit()
    raise RuntimeError("interrupted")


async def test_an_interrupted_upgrade_changes_nothing_and_runs_again(tmp_path, monkeypatch):
    expected = await _fresh_schema(tmp_path, monkeypatch)

    monkeypatch.setenv("BRN_HOME", str(tmp_path / "old"))
    get_db_path().parent.mkdir(parents=True)
    async with aiosqlite.connect(get_db_path()) as conn:
        await conn.executescript(OLD_SCHEMA)
        before = [line async for line in conn.iterdump()]

    with monkeypatch.context() as patch:
        _use_migrations(patch, [*db.MIGRATIONS, _interrupted_step])
        with pytest.raises(RuntimeError, match="interrupted"):
            await init_db()

    for path in (get_db_path(), get_db_backup_path()):
        async with aiosqlite.connect(path) as conn:
            assert await _user_version(conn) == 0
            assert [line async for line in conn.iterdump()] == before

    await init_db()

    async with aiosqlite.connect(get_db_path()) as conn:
        assert await _user_version(conn) == SCHEMA_VERSION
        assert await _schema(conn) == expected
        cur = await conn.execute("SELECT content FROM journals")
        assert await cur.fetchall() == [("A good day",)]


async def test_an_interrupted_first_start_still_gets_the_default_exclusions(tmp_home, monkeypatch):
    with monkeypatch.context() as patch:
        _use_migrations(patch, [*db.MIGRATIONS, _interrupted_step])
        with pytest.raises(RuntimeError, match="interrupted"):
            await init_db()

    await init_db()

    async with aiosqlite.connect(get_db_path()) as conn:
        cur = await conn.execute("SELECT app_name FROM app_exclusions ORDER BY id")
        assert [name for (name,) in await cur.fetchall()] == list(default_excluded_apps())
    assert not get_db_backup_path().exists(), "there was nothing to back up"


async def test_a_newer_database_is_refused_and_left_alone(tmp_home):
    await init_db()
    async with aiosqlite.connect(get_db_path()) as conn:
        await conn.execute(f"PRAGMA user_version = {SCHEMA_VERSION + 1}")
        await conn.commit()

    with pytest.raises(NewerDatabaseError, match="Install the latest 2brn"):
        await init_db()

    async with aiosqlite.connect(get_db_path()) as conn:
        assert await _user_version(conn) == SCHEMA_VERSION + 1
    assert not get_db_backup_path().exists()
