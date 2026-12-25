"""Take your data out, or remove it all (Settings → Data).

``build_export_zip`` writes a zip that needs no app to read: journals and blog
posts and chats as Markdown, activities as JSON, and — when asked — screenshots as plain
JPEGs (decrypted with the in-memory key when screenshot encryption is on).

``wipe_brn_home`` removes the whole data directory. It runs at daemon shutdown,
after every service has stopped (see ``main.lifespan``), so nothing is writing
to the files while they're deleted; the next start creates a fresh database. If the
daemon stops before the wipe finishes, the next start finishes it first
(``finish_pending_wipe``).
"""

from __future__ import annotations

import asyncio
import json
import logging
import re
import shutil
import zipfile
from datetime import UTC, datetime
from pathlib import Path

import aiosqlite
from cryptography.exceptions import InvalidTag

from brn_daemon.db import get_brn_home, get_conn
from brn_daemon.encryption import ENCRYPTED_EXT, decrypt_bytes
from brn_daemon.timeutil import utc_to_local

logger = logging.getLogger(__name__)

_README = """\
2brn data export — {exported_at}

journals/YYYY-MM-DD.md   one Markdown file per daily journal
blog/YYYY-MM-DD.md       one Markdown file per blog post
chats/                   one Markdown file per chat conversation
activities.json          every classified activity (times are UTC)
screenshots/             the captured screenshots as JPEGs (only if you chose to include them);
                         an unchanged screen is saved once, not once a minute
"""


async def _fetch_export_rows() -> tuple[list[dict], list[dict], list[dict]]:
    async with get_conn() as conn:
        conn.row_factory = aiosqlite.Row
        cur = await conn.execute("SELECT date, content FROM journals ORDER BY date")
        journals = [dict(r) for r in await cur.fetchall()]
        cur = await conn.execute("SELECT date, content FROM blog_posts ORDER BY date")
        blog_posts = [dict(r) for r in await cur.fetchall()]
        cur = await conn.execute(
            "SELECT a.id, a.started_at, COALESCE(a.app_name_override, c.app_name) AS app_name, "
            "c.window_title, a.summary, a.tags, a.task_category, a.productivity_state, "
            "a.category_overridden_by_user "
            "FROM activities a LEFT JOIN captures c ON c.id = a.capture_id "
            "ORDER BY a.started_at"
        )
        activities = [dict(r) for r in await cur.fetchall()]
    return journals, blog_posts, activities


async def _fetch_chats() -> list[tuple[str, str]]:
    """``(file name, Markdown)`` for every chat conversation, oldest first."""
    async with get_conn() as conn:
        cur = await conn.execute(
            "SELECT id, title, created_at FROM chat_conversations ORDER BY created_at"
        )
        conversations = list(await cur.fetchall())
        cur = await conn.execute(
            "SELECT conversation_id, role, content, error, sources FROM chat_messages ORDER BY id"
        )
        messages: dict[str, list] = {}
        for conversation_id, *message in await cur.fetchall():
            messages.setdefault(conversation_id, []).append(message)
    return [
        (
            _chat_file_name(cid, title, created_at),
            _chat_markdown(title, created_at, messages.get(cid, [])),
        )
        for cid, title, created_at in conversations
    ]


def _chat_file_name(conversation_id: str, title: str, created_at: str) -> str:
    """Readable, valid on every OS, and unique: titles repeat, so part of the id is in it."""
    slug = re.sub(r"[^\w]+", "-", title.lower()).strip("-_")[:50].strip("-_")
    return (
        "-".join(
            p for p in (f"{utc_to_local(created_at):%Y-%m-%d}", slug, conversation_id[:8]) if p
        )
        + ".md"
    )


def _chat_markdown(title: str, created_at: str, messages: list) -> str:
    parts = [f"# {title}", f"_{utc_to_local(created_at):%Y-%m-%d %H:%M}_"]
    for role, content, error, sources in messages:
        parts.append(f"## {'You' if role == 'user' else '2brn'}")
        parts.append(content or "_No reply_")
        if error:
            parts.append("_(This reply failed or was stopped.)_")
        if sources:
            parts.append(
                "Sources:\n\n"
                + "\n".join(
                    f"{i}. {s['title']}{f', {s["start"][:16].replace("T", " ")}' if s['start'] else ''}: "
                    + " ".join(s["text"].split())
                    for i, s in enumerate(json.loads(sources), start=1)
                )
            )
    return "\n\n".join(parts) + "\n"


def _write_screenshots(zf: zipfile.ZipFile, key: bytes | None) -> None:
    root = get_brn_home() / "screenshots"
    if not root.exists():
        return
    for path in sorted(p for p in root.rglob("*") if p.is_file()):
        rel = path.relative_to(root).as_posix()
        data = path.read_bytes()
        if rel.endswith(ENCRYPTED_EXT):
            if key is None:
                logger.warning(
                    "Export: skipping %s — encrypted and no screenshot password is loaded", rel
                )
                continue
            try:
                data = decrypt_bytes(data, key)
            except (InvalidTag, ValueError):
                logger.warning("Export: skipping %s — it doesn't decrypt with the loaded key", rel)
                continue
            rel = rel.removesuffix(".enc")
        # JPEGs are already compressed — store them as-is.
        zf.writestr(f"screenshots/{rel}", data, compress_type=zipfile.ZIP_STORED)


async def build_export_zip(
    dest: Path, *, include_screenshots: bool, screenshot_key: bytes | None
) -> None:
    """Write the export zip to ``dest``. Blocking zip work runs off the event loop."""
    journals, blog_posts, activities = await _fetch_export_rows()
    chats = await _fetch_chats()

    def _write() -> None:
        with zipfile.ZipFile(dest, "w", compression=zipfile.ZIP_DEFLATED) as zf:
            zf.writestr(
                "README.txt",
                _README.format(exported_at=datetime.now(UTC).isoformat(timespec="seconds")),
            )
            for j in journals:
                zf.writestr(f"journals/{j['date']}.md", j["content"] or "")
            for b in blog_posts:
                zf.writestr(f"blog/{b['date']}.md", b["content"] or "")
            for name, text in chats:
                zf.writestr(f"chats/{name}", text)
            zf.writestr("activities.json", json.dumps(activities, indent=2, ensure_ascii=False))
            if include_screenshots:
                _write_screenshots(zf, screenshot_key)

    await asyncio.get_running_loop().run_in_executor(None, _write)


def is_safe_to_wipe(home: Path) -> bool:
    """Only wipe a folder that is clearly 2brn's own data folder.

    Delete-all removes the whole ``BRN_HOME`` folder, so refuse unless it holds a
    2brn database, and never the user's home folder or one of its parents (in case
    ``BRN_HOME`` is ever pointed somewhere shared).
    """
    return not _is_user_home_or_above(home) and (home / "2brn.db").is_file()


def _is_user_home_or_above(home: Path) -> bool:
    home, user_home = home.resolve(), Path.home().resolve()
    return home == user_home or home in user_home.parents


# Written when "Delete all my data" is confirmed, removed only once everything else is
# gone. If the daemon is stopped before or during the wipe (it runs at shutdown), the
# next start finishes it: see finish_pending_wipe.
WIPE_MARKER = "wipe-pending"


def mark_wipe_pending() -> None:
    (get_brn_home() / WIPE_MARKER).touch()


def wipe_brn_home() -> None:
    """Delete everything 2brn stores under ``~/.2brn`` (or ``$BRN_HOME``), the
    wipe-pending marker last, so a wipe that fails part-way is finished next start."""
    home = get_brn_home()
    if home.exists():
        marker = home / WIPE_MARKER
        for child in home.iterdir():
            if child == marker:
                continue
            if child.is_dir() and not child.is_symlink():
                shutil.rmtree(child)
            else:
                child.unlink()
        shutil.rmtree(home)
    logger.info("Deleted all 2brn data in %s", home)


def finish_pending_wipe() -> bool:
    """Finish a "Delete all my data" that was interrupted. Call before anything opens
    the data. True if it wiped. (The marker is proof enough that the folder is 2brn's:
    a part-finished wipe may already have removed the database.)"""
    home = get_brn_home()
    if not (home / WIPE_MARKER).is_file() or _is_user_home_or_above(home):
        return False
    logger.warning('Finishing an interrupted "Delete all my data"')
    wipe_brn_home()
    return True
