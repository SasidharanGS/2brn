import os
import platform
import re
from contextlib import asynccontextmanager
from pathlib import Path

import aiosqlite

# Seeded into app_exclusions when the database is first created, so password
# managers are never captured out of the box. Each OS reports apps by a different
# name (see capture.py), so each has its own list; users can remove any of them in
# Settings -> Excluded Apps.
DEFAULT_EXCLUDED_APPS_BY_OS = {
    # The app's name (NSRunningApplication.localizedName).
    "Darwin": (
        "1Password",
        "Bitwarden",
        "KeePassXC",
        "Keeper Password Manager",
        "Proton Pass",
        "Passwords",
        "Keychain Access",
    ),
    # The exe's FileDescription. Windows has no password app of its own: Credential
    # Manager is a Control Panel page inside File Explorer, which can't be excluded
    # without excluding every Explorer window.
    "Windows": (
        "1Password",
        "Bitwarden",
        "KeePassXC",
        "Keeper Password Manager",
        "Proton Pass",
    ),
    # The X11 WM_CLASS class name. Electron apps (all but KeePassXC here) report their
    # product name on older Electron versions; newer ones report their package.json
    # desktopName or else a lower-case slug of the product name ("proton-pass").
    # Exclusions match regardless of case (#296), so a name is listed twice only when
    # the two forms differ by more than case. On GNOME Wayland a window is matched by
    # both the name GNOME shows for its app (its .desktop Name, which is how the
    # others here are named too) and its WM_CLASS / Wayland app id (capture.py); on
    # other Wayland desktops by its app id alone.
    "Linux": (
        "1Password",
        "Bitwarden",
        "KeePassXC",
        "Keeper Password Manager",
        "keeper-password-manager",
        "Proton Pass",
        "proton-pass",
        "Seahorse",  # GNOME Passwords and Keys (X11)
        "org.gnome.seahorse.Application",  # the same on Wayland, in every language
        "kwalletmanager5",  # KDE Wallet Manager (KDE Gear 23.08 and earlier)
        "kwalletmanager",  # KDE Wallet Manager (later)
        # On KDE Plasma, Sway and Hyprland (Wayland), a native Wayland window is named by
        # its app id, which for these Qt apps is their desktop file name.
        "org.keepassxc.KeePassXC",
        "org.kde.kwalletmanager5",
        "org.kde.kwalletmanager",
    ),
}


def default_excluded_apps() -> tuple[str, ...]:
    """The excluded apps a new database starts with on this OS."""
    return DEFAULT_EXCLUDED_APPS_BY_OS.get(platform.system(), ())


def get_brn_home() -> Path:
    override = os.environ.get("BRN_HOME")
    if override:
        return Path(override)
    return Path.home() / ".2brn"


def ensure_brn_home() -> Path:
    """Create the data folder if needed, readable only by its owner.

    On macOS and Linux the folder is set to 0700 every time, which also tightens a
    folder made earlier with default permissions. Windows has no mode bits: the
    default folder sits in the user's profile (``%USERPROFILE%\\.2brn``) and inherits
    its access list, which already limits it to that user, SYSTEM and administrators.
    """
    home = get_brn_home()
    home.mkdir(mode=0o700, parents=True, exist_ok=True)
    if os.name != "nt":
        home.chmod(0o700)
    return home


def get_db_path() -> Path:
    return get_brn_home() / "2brn.db"


def screenshot_path(stored: str) -> Path:
    """Where the screenshot a captures row names is now.

    Rows hold the full path at the time of capture, but the data folder can have moved
    since (even to another OS). Screenshots are always at screenshots/YYYY/MM/DD/<name>,
    so only those last four parts count.
    """
    return get_brn_home() / "screenshots" / Path(*re.split(r"[\\/]", stored)[-4:])


def get_db_backup_path() -> Path:
    """The copy init_db() makes before an upgrade; the daily purge deletes it after a week."""
    return get_brn_home() / "2brn.db.bak"


@asynccontextmanager
async def get_conn(path: str | Path | None = None):
    """Open an aiosqlite connection with foreign keys + a busy timeout enabled.

    foreign_keys must be set per-connection for ON DELETE CASCADE to fire, and
    busy_timeout lets concurrent writers (inference workers, the capture loop,
    request handlers) wait briefly for the write lock instead of raising
    'database is locked'. WAL itself is already enabled in init_db().
    """
    async with aiosqlite.connect(path or get_db_path()) as conn:
        await conn.execute("PRAGMA foreign_keys = ON")
        await conn.execute("PRAGMA busy_timeout = 5000")
        yield conn


class NewerDatabaseError(RuntimeError):
    """The database was last used by a newer 2brn than this one."""


async def init_db() -> bool:
    """Create the database, or bring an existing one up to SCHEMA_VERSION. True if it's new.

    The schema version lives in SQLite's PRAGMA user_version (0 on a new or a
    pre-versioning database); MIGRATIONS[i] upgrades version i to i + 1. Every pending
    migration and the new version commit together, so an interrupted upgrade leaves the
    database as it was and the next start runs it again.

    To change the schema, append a new function — never edit a shipped one.
    """
    home = ensure_brn_home()
    (home / "screenshots").mkdir(exist_ok=True)

    # autocommit=True leaves transactions to the BEGIN and COMMIT below: in sqlite3's
    # default mode, a migration's executescript() or commit() would end ours early.
    async with aiosqlite.connect(get_db_path(), autocommit=True) as conn:
        await conn.execute("PRAGMA journal_mode=WAL")
        cur = await conn.execute("PRAGMA user_version")
        version = (await cur.fetchone() or (0,))[0]
        if version > SCHEMA_VERSION:
            raise NewerDatabaseError(
                f"Your 2brn data was last used by a newer version of 2brn (it is at version {version}; "
                f"this 2brn reads up to {SCHEMA_VERSION}). Nothing was changed. Install the latest 2brn "
                "from https://github.com/SasidharanGS/2brn/releases"
            )
        if version == SCHEMA_VERSION:
            return False

        # A database without a captures table is brand new (not an upgrade).
        cur = await conn.execute(
            "SELECT 1 FROM sqlite_master WHERE type='table' AND name='captures'"
        )
        is_new_db = await cur.fetchone() is None
        if not is_new_db:
            await _back_up(conn)

        await conn.execute("BEGIN IMMEDIATE")
        for step in MIGRATIONS[version:]:
            await step(conn)
        if is_new_db:
            await conn.executemany(
                "INSERT INTO app_exclusions (app_name) VALUES (?)",
                [(name,) for name in default_excluded_apps()],
            )
        await conn.execute(f"PRAGMA user_version = {SCHEMA_VERSION}")
        await conn.execute("COMMIT")
        return is_new_db


async def _back_up(conn: aiosqlite.Connection) -> None:
    """Copy the database to get_db_backup_path(), replacing the previous backup."""
    path = get_db_backup_path()
    path.unlink(missing_ok=True)
    async with aiosqlite.connect(path) as backup:
        await conn.backup(backup)


async def _v1_baseline(conn: aiosqlite.Connection) -> None:
    """Version 1: the schema as it stood when versioning was introduced.

    Every database created before then reports user_version 0, whatever its
    vintage, so this step must adopt all of them: each statement is guarded
    (IF NOT EXISTS, column checks, try/except) and is a no-op on a database
    that already has the current schema. Later migrations can rely on the
    exact v1 schema and need no such guards.
    """
    try:
        await conn.execute("ALTER TABLE captures ADD COLUMN monitor_index INTEGER")
        await conn.commit()
    except aiosqlite.OperationalError:
        pass  # Column already exists — safe to ignore

    try:
        await conn.execute("ALTER TABLE activities ADD COLUMN app_name_override TEXT")
        await conn.commit()
    except aiosqlite.OperationalError:
        pass  # Column already exists — safe to ignore

    await conn.executescript("""
        CREATE TABLE IF NOT EXISTS captures (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            captured_at DATETIME NOT NULL,
            app_name TEXT,
            window_title TEXT,
            file_path TEXT,
            ocr_text TEXT,
            phash TEXT,
            trigger TEXT CHECK(trigger IN ('heartbeat', 'change')),
            monitor_index INTEGER
        );

        CREATE TABLE IF NOT EXISTS activities (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            capture_id INTEGER REFERENCES captures(id) ON DELETE CASCADE,
            started_at DATETIME NOT NULL,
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
            category_overridden_by_user INTEGER DEFAULT 0,
            app_name_override TEXT
        );

        CREATE TABLE IF NOT EXISTS journals (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            date DATE NOT NULL UNIQUE,
            content TEXT,
            generated_at DATETIME,
            edited_by_user INTEGER DEFAULT 0
        );

        CREATE TABLE IF NOT EXISTS user_instructions (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            title TEXT NOT NULL,
            body TEXT NOT NULL,
            enabled INTEGER NOT NULL DEFAULT 1,
            created_at DATETIME NOT NULL
        );

        CREATE TABLE IF NOT EXISTS app_exclusions (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            app_name TEXT UNIQUE NOT NULL,
            added_at DATETIME DEFAULT CURRENT_TIMESTAMP
        );

        CREATE TABLE IF NOT EXISTS blog_posts (
            id             INTEGER PRIMARY KEY AUTOINCREMENT,
            date           TEXT NOT NULL,
            content        TEXT,
            generated_at   TEXT NOT NULL,
            edited_by_user INTEGER NOT NULL DEFAULT 0,
            UNIQUE(date)
        );

        CREATE TABLE IF NOT EXISTS plugins (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            name TEXT NOT NULL UNIQUE,
            command TEXT NOT NULL,
            args TEXT NOT NULL DEFAULT '[]',
            env_keys TEXT NOT NULL DEFAULT '[]',
            enabled INTEGER NOT NULL DEFAULT 1,
            created_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
            last_health_at DATETIME,
            last_health_ok INTEGER,
            last_health_error TEXT
        );

        CREATE TABLE IF NOT EXISTS plugin_rules (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            plugin_id INTEGER NOT NULL REFERENCES plugins(id) ON DELETE CASCADE,
            title TEXT NOT NULL,
            rule_text TEXT NOT NULL,
            enabled INTEGER NOT NULL DEFAULT 1,
            trigger TEXT NOT NULL,
            tool_name TEXT,
            args_template TEXT,
            parse_status TEXT NOT NULL DEFAULT 'pending',
            parse_error TEXT,
            parsed_at DATETIME,
            created_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP
        );

        CREATE TABLE IF NOT EXISTS plugin_rule_executions (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            rule_id INTEGER NOT NULL REFERENCES plugin_rules(id) ON DELETE CASCADE,
            started_at DATETIME NOT NULL,
            ended_at DATETIME,
            status TEXT NOT NULL,
            error TEXT,
            payload TEXT,
            result TEXT
        );

        CREATE TABLE IF NOT EXISTS shared_notes (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            title TEXT,
            text TEXT NOT NULL,
            source_url TEXT,
            tags TEXT,
            source TEXT NOT NULL DEFAULT 'mobile-share',
            chroma_id TEXT,
            embedded INTEGER NOT NULL DEFAULT 0,
            created_at DATETIME NOT NULL,
            client_id TEXT
        );

        -- Per-device LAN tokens. Each paired phone gets its own token; we
        -- store only its SHA-256 hash so a DB leak never exposes a live
        -- credential. Revoke = delete the row (independent of the master
        -- loopback token and of every other device).
        CREATE TABLE IF NOT EXISTS devices (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            name TEXT NOT NULL,
            token_hash TEXT NOT NULL UNIQUE,
            created_at TEXT NOT NULL,
            last_seen_at TEXT
        );

        CREATE INDEX IF NOT EXISTS idx_captures_captured_at ON captures(captured_at);
        CREATE INDEX IF NOT EXISTS idx_captures_monitor ON captures(monitor_index);
        CREATE INDEX IF NOT EXISTS idx_activities_capture_id ON activities(capture_id);
        CREATE INDEX IF NOT EXISTS idx_activities_started_at ON activities(started_at);
        CREATE INDEX IF NOT EXISTS idx_activities_task_category ON activities(task_category);
        CREATE INDEX IF NOT EXISTS idx_activities_productivity_state ON activities(productivity_state);
        CREATE INDEX IF NOT EXISTS idx_journals_date ON journals(date ASC);
        CREATE INDEX IF NOT EXISTS idx_blog_posts_date ON blog_posts(date);
        CREATE INDEX IF NOT EXISTS idx_plugin_rules_plugin_id ON plugin_rules(plugin_id);
        CREATE INDEX IF NOT EXISTS idx_plugin_rules_trigger ON plugin_rules(trigger);
        CREATE INDEX IF NOT EXISTS idx_plugin_rule_executions_rule_id ON plugin_rule_executions(rule_id);
        CREATE INDEX IF NOT EXISTS idx_plugin_rule_executions_started_at ON plugin_rule_executions(started_at DESC);
        CREATE INDEX IF NOT EXISTS idx_shared_notes_created_at ON shared_notes(created_at DESC);
    """)
    await conn.commit()

    # Migration: client-supplied idempotency key for POST /ingest/note, so a phone
    # retrying a push that already landed doesn't create a duplicate note. Runs after
    # the CREATE TABLE above (which includes the column) so both fresh and existing
    # databases end up with the column and its partial unique index.
    try:
        await conn.execute("ALTER TABLE shared_notes ADD COLUMN client_id TEXT")
        await conn.commit()
    except aiosqlite.OperationalError:
        pass  # Column already exists — safe to ignore
    await conn.execute(
        "CREATE UNIQUE INDEX IF NOT EXISTS idx_shared_notes_client_id "
        "ON shared_notes(client_id) WHERE client_id IS NOT NULL"
    )
    await conn.commit()

    # Migration: strip +00:00 suffix from timestamps stored with tz offset.
    # Safe to run multiple times — rows without the suffix are unaffected.
    await conn.execute(
        "UPDATE activities SET started_at = REPLACE(started_at, '+00:00', '') "
        "WHERE started_at LIKE '%+00:00'"
    )
    await conn.execute(
        "UPDATE captures SET captured_at = REPLACE(captured_at, '+00:00', '') "
        "WHERE captured_at LIKE '%+00:00'"
    )
    await conn.commit()

    cur = await conn.execute(
        "SELECT sql FROM sqlite_master WHERE type='table' AND name='activities'"
    )
    activities_ddl = (await cur.fetchone() or ("",))[0]
    if activities_ddl and "ON DELETE CASCADE" not in activities_ddl:
        # Frozen historical migration: reproduces the schema as it was at
        # the time (incl. ended_at — dropped by a later step below) because
        # the positional INSERT…SELECT * must match the old column order.
        await conn.executescript("""
            PRAGMA foreign_keys = OFF;

            ALTER TABLE activities RENAME TO activities_old;

            CREATE TABLE activities (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                capture_id INTEGER REFERENCES captures(id) ON DELETE CASCADE,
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
                category_overridden_by_user INTEGER DEFAULT 0,
                app_name_override TEXT
            );

            INSERT INTO activities SELECT * FROM activities_old;

            DROP TABLE activities_old;

            CREATE INDEX IF NOT EXISTS idx_activities_capture_id ON activities(capture_id);
            CREATE INDEX IF NOT EXISTS idx_activities_started_at ON activities(started_at);
            CREATE INDEX IF NOT EXISTS idx_activities_task_category ON activities(task_category);
            CREATE INDEX IF NOT EXISTS idx_activities_productivity_state ON activities(productivity_state);

            PRAGMA foreign_keys = ON;
        """)
        await conn.commit()

    # activities.ended_at was never written by any code path — durations
    # are derived session blocks (sessions.py), not stored spans. Drop the
    # column wherever an older schema still carries it (no index or
    # constraint references it, so DROP COLUMN is safe).
    cur = await conn.execute(
        "SELECT 1 FROM pragma_table_info('activities') WHERE name = 'ended_at'"
    )
    if await cur.fetchone():
        await conn.execute("ALTER TABLE activities DROP COLUMN ended_at")
        await conn.commit()


async def _v2_monitor_name(conn: aiosqlite.Connection) -> None:
    """Version 2: the OS's name for the monitor each capture came from (#366), for the
    Timeline's lane labels. NULL where the OS gives none, and on older captures: the
    monitor layout may have changed since, so they can't be backfilled."""
    await conn.execute("ALTER TABLE captures ADD COLUMN monitor_name TEXT")


async def _v3_chat_history(conn: aiosqlite.Connection) -> None:
    """Version 3: saved chat conversations (#373), so a conversation survives leaving
    the Chat screen or restarting the app and can be reopened from its history.

    Conversation ids are UUIDs minted by the client, so it can address a conversation
    before its first answer arrives. ``error`` marks a failed or cut-off reply: shown,
    but never sent back to the model as conversation history."""
    await conn.executescript("""
        CREATE TABLE chat_conversations (
            id TEXT PRIMARY KEY,
            title TEXT NOT NULL,
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL
        );

        CREATE TABLE chat_messages (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            conversation_id TEXT NOT NULL REFERENCES chat_conversations(id) ON DELETE CASCADE,
            role TEXT NOT NULL CHECK(role IN ('user', 'assistant')),
            content TEXT NOT NULL,
            error INTEGER NOT NULL DEFAULT 0,
            created_at TEXT NOT NULL
        );

        CREATE INDEX idx_chat_conversations_updated_at ON chat_conversations(updated_at DESC);
        CREATE INDEX idx_chat_messages_conversation_id ON chat_messages(conversation_id, id);
    """)


async def _v4_chat_period(conn: aiosqlite.Connection) -> None:
    """Version 4: the period a chat reply was answered from (#382), as JSON
    ``{"start", "end", "named"}`` in local time. ``named`` is true when the question, not
    the calendar, chose it: a follow-up that names no date then keeps it. NULL when every
    date was searched, on questions, and on older replies."""
    await conn.execute("ALTER TABLE chat_messages ADD COLUMN period TEXT")


async def _v5_chat_sources(conn: aiosqlite.Connection) -> None:
    """Version 5: the entries a chat reply cited (#383), as a JSON list in the order of
    the numbers in its text. A copy, not a reference: the text stays readable after the
    capture behind it is purged."""
    await conn.execute("ALTER TABLE chat_messages ADD COLUMN sources TEXT")


async def _v6_classify_failed(conn: aiosqlite.Connection) -> None:
    """Version 6: set on a capture the AI provider rejected, or answered unreadably (#358),
    so the catch-up doesn't send it again. Cleared when the provider changes."""
    await conn.execute("ALTER TABLE captures ADD COLUMN classify_failed INTEGER NOT NULL DEFAULT 0")


async def _v7_vectors(conn: aiosqlite.Connection) -> None:
    """Version 7: the search index moves into this database (#352), see search_index.py.

    Repeated captures share the vector of the first one, so activities point at it. The
    vectors themselves start out missing: SearchIndex.fill() makes them from the texts here
    after start-up. ``search_model`` holds one row, the model that made them."""
    await conn.executescript("""
        CREATE TABLE vectors (id INTEGER PRIMARY KEY, vector BLOB NOT NULL);

        CREATE TABLE note_vectors (
            id TEXT PRIMARY KEY,
            title TEXT NOT NULL,
            notebook TEXT NOT NULL,
            text TEXT NOT NULL,
            timestamp TEXT,
            vector BLOB NOT NULL
        );

        CREATE TABLE search_model (id TEXT NOT NULL);

        ALTER TABLE activities ADD COLUMN vector_id INTEGER;
        UPDATE activities SET vector_id = CASE
            WHEN chroma_id LIKE 'activity-%' THEN CAST(substr(chroma_id, 10) AS INTEGER) ELSE id
        END;
        ALTER TABLE activities DROP COLUMN chroma_id;
        CREATE INDEX idx_activities_vector_id ON activities(vector_id);

        ALTER TABLE shared_notes DROP COLUMN chroma_id;
        ALTER TABLE shared_notes DROP COLUMN embedded;
    """)


MIGRATIONS = [
    _v1_baseline,
    _v2_monitor_name,
    _v3_chat_history,
    _v4_chat_period,
    _v5_chat_sources,
    _v6_classify_failed,
    _v7_vectors,
]
SCHEMA_VERSION = len(MIGRATIONS)
