"""Thin data-access layer.

Plain async functions over :func:`brn_daemon.db.get_conn` that own a piece of
schema knowledge, so callers don't reach into table/column conventions
directly. Not an ORM — just the seam where SQL lives.

Seeded with the capture file-path bookkeeping that previously lived in
``encryption.py`` (which should stay pure crypto + file I/O, not know about the
``captures`` table). Future per-aggregate query extraction can land here.
"""

from __future__ import annotations

import hashlib
import json
import logging
import re
import secrets
import sqlite3
from collections.abc import Callable
from datetime import UTC, date, datetime
from pathlib import Path

from brn_daemon.chat_citations import strip_citations
from brn_daemon.db import get_conn, screenshot_path
from brn_daemon.timeutil import local_day_bounds_utc

logger = logging.getLogger(__name__)

# Captures still waiting for an activity: readable text, and not refused by the provider.
# length(trim(...)) >= 20 mirrors is_text_sparse as a coarse pre-filter; callers check the
# text with is_text_sparse, which stays the authority.
UNCLASSIFIED_SQL = """FROM captures c LEFT JOIN activities a ON a.capture_id = c.id
    WHERE a.id IS NULL AND c.classify_failed = 0
      AND length(trim(COALESCE(c.ocr_text, ''))) >= 20"""


def _hash_token(token: str) -> str:
    """SHA-256 hex of a bearer token.

    Device tokens are 256-bit random (``secrets.token_urlsafe(32)``), so a plain
    SHA-256 is enough to make the stored value useless to an attacker — there is
    nothing to brute-force. No salt/KDF needed (those defend low-entropy
    passwords, not random tokens).
    """
    return hashlib.sha256(token.encode()).hexdigest()


async def create_device(name: str) -> tuple[int, str]:
    """Mint a per-device LAN token, store its hash, return ``(id, token)``.

    The plaintext token is returned **once** (for the pairing QR / manual entry)
    and never persisted — only its hash is.
    """
    token = secrets.token_urlsafe(32)
    now = datetime.now(UTC).isoformat()
    async with get_conn() as conn:
        cur = await conn.execute(
            "INSERT INTO devices (name, token_hash, created_at) VALUES (?, ?, ?)",
            (name.strip() or "device", _hash_token(token), now),
        )
        await conn.commit()
        return cur.lastrowid or 0, token


async def list_devices() -> list[dict]:
    """Paired devices, newest first. Never exposes the token (or its hash)."""
    async with get_conn() as conn:
        cur = await conn.execute(
            "SELECT id, name, created_at, last_seen_at FROM devices ORDER BY id DESC"
        )
        rows = await cur.fetchall()
    return [{"id": r[0], "name": r[1], "created_at": r[2], "last_seen_at": r[3]} for r in rows]


async def device_id_for_token(token: str) -> int | None:
    """Return the device id whose stored hash matches ``token``, else ``None``."""
    if not token:
        return None
    async with get_conn() as conn:
        cur = await conn.execute(
            "SELECT id FROM devices WHERE token_hash = ?", (_hash_token(token),)
        )
        row = await cur.fetchone()
    return row[0] if row else None


async def touch_device(device_id: int) -> None:
    """Best-effort update of a device's ``last_seen_at`` (callers throttle)."""
    now = datetime.now(UTC).isoformat()
    async with get_conn() as conn:
        await conn.execute("UPDATE devices SET last_seen_at = ? WHERE id = ?", (now, device_id))
        await conn.commit()


async def delete_device(device_id: int) -> bool:
    """Revoke a device. Returns ``True`` if a row was removed."""
    async with get_conn() as conn:
        cur = await conn.execute("DELETE FROM devices WHERE id = ?", (device_id,))
        await conn.commit()
        return (cur.rowcount or 0) > 0


async def count_captures_today() -> int:
    """0 if the database can't be read: the app must still see that the daemon is up."""
    lo, hi = local_day_bounds_utc(date.today().isoformat())
    try:
        async with get_conn() as conn:
            cur = await conn.execute(
                "SELECT COUNT(*) FROM captures WHERE captured_at >= ? AND captured_at <= ?",
                (lo, hi),
            )
            return (await cur.fetchone() or (0,))[0]
    except sqlite3.Error:
        logger.exception("Could not count today's captures")
        return 0


async def capture_screenshot(capture_id: int) -> Path | None:
    """The capture's screenshot file, or None if there is no such capture or it has none."""
    async with get_conn() as conn:
        cur = await conn.execute("SELECT file_path FROM captures WHERE id = ?", (capture_id,))
        row = await cur.fetchone()
    return screenshot_path(row[0]) if row and row[0] else None


async def mark_captures_encrypted() -> int:
    """Point each capture whose screenshot is now encrypted at its ``.enc`` file.

    Run after :func:`brn_daemon.encryption.encrypt_existing_screenshots`. Follows what's
    on disk, so a screenshot that couldn't be encrypted keeps its ``.jpg`` path.
    Returns the number of rows updated.
    """
    return await _repoint_captures(".jpg", lambda p: p.with_name(p.name + ".enc"))


async def mark_captures_decrypted() -> int:
    """Point each capture whose screenshot is now decrypted back at its ``.jpg`` file.

    Run after :func:`brn_daemon.encryption.decrypt_all_screenshots`. Follows what's on
    disk, so a screenshot that couldn't be decrypted keeps its ``.enc`` path.
    Returns the number of rows updated.
    """
    return await _repoint_captures(".jpg.enc", lambda p: p.with_suffix(""))


async def _repoint_captures(suffix: str, converted: Callable[[Path], Path]) -> int:
    async with get_conn() as conn:
        cur = await conn.execute(
            "SELECT id, file_path FROM captures WHERE file_path LIKE ?",
            (f"%{suffix}",),
        )
        moved = [
            (str(converted(path)), row_id)
            for row_id, path in [(r[0], screenshot_path(r[1])) for r in await cur.fetchall()]
            if not path.exists() and converted(path).exists()
        ]
        await conn.executemany("UPDATE captures SET file_path = ? WHERE id = ?", moved)
        await conn.commit()
        return len(moved)


async def plugin_env_keys() -> list[tuple[str, str]]:
    """Every ``(plugin_name, env_key)`` pair — the names of plugin keychain entries."""
    async with get_conn() as conn:
        cur = await conn.execute("SELECT name, env_keys FROM plugins WHERE env_keys != '[]'")
        rows = await cur.fetchall()
    return [(name, key) for name, env_keys in rows for key in json.loads(env_keys or "[]")]


# ── Chat history (#373) ──────────────────────────────────────────────────────

CHAT_TITLE_CHARS = 80
CHAT_PREVIEW_CHARS = 160


def _chat_title(question: str) -> str:
    """A conversation's title: its first question on one line, cut at a word."""
    title = " ".join(question.split())
    if len(title) <= CHAT_TITLE_CHARS:
        return title
    return title[:CHAT_TITLE_CHARS].rsplit(" ", 1)[0] + "…"


def _chat_preview(content: str) -> str:
    """The start of a message as plain text: no list or heading marks, emphasis or citations."""
    text = re.sub(r"^\s*(?:#{1,6}|[-*+]|\d+\.)\s+", "", content, flags=re.MULTILINE)
    text = strip_citations(text.replace("**", "").replace("`", ""))
    return " ".join(text.split())[:CHAT_PREVIEW_CHARS]


async def add_chat_message(
    conversation_id: str,
    role: str,
    content: str,
    *,
    error: bool = False,
    period: dict | None = None,
    sources: list[dict] | None = None,
) -> None:
    """Append a turn to a conversation, creating the conversation on its first question
    (titled after it). Bumps ``updated_at`` so the history lists it first. ``period`` is
    what a reply was answered from (see db._v4_chat_period); ``sources`` are the entries it
    cited."""
    now = datetime.now(UTC).isoformat()
    async with get_conn() as conn:
        await conn.execute(
            "INSERT INTO chat_conversations (id, title, created_at, updated_at) VALUES (?, ?, ?, ?) "
            "ON CONFLICT(id) DO UPDATE SET updated_at = excluded.updated_at",
            (conversation_id, _chat_title(content) or "untitled", now, now),
        )
        await conn.execute(
            "INSERT INTO chat_messages (conversation_id, role, content, error, period, sources, created_at) "
            "VALUES (?, ?, ?, ?, ?, ?, ?)",
            (
                conversation_id,
                role,
                content,
                int(error),
                json.dumps(period) if period else None,
                json.dumps(sources) if sources else None,
                now,
            ),
        )
        await conn.commit()


async def drop_last_reply(conversation_id: str) -> None:
    """Delete whatever answered the conversation's latest question, to answer it again."""
    async with get_conn() as conn:
        await conn.execute(
            "DELETE FROM chat_messages WHERE conversation_id = ? AND role = 'assistant' AND id > "
            "(SELECT MAX(id) FROM chat_messages WHERE conversation_id = ? AND role = 'user')",
            (conversation_id, conversation_id),
        )
        await conn.commit()


async def last_reply_period(conversation_id: str) -> dict | None:
    """The period the conversation's latest reply was answered from, if any."""
    async with get_conn() as conn:
        cur = await conn.execute(
            "SELECT period FROM chat_messages WHERE conversation_id = ? AND role = 'assistant' "
            "ORDER BY id DESC LIMIT 1",
            (conversation_id,),
        )
        row = await cur.fetchone()
    return json.loads(row[0]) if row and row[0] else None


async def list_chat_conversations(limit: int = 200) -> list[dict]:
    """Saved conversations, most recently active first, each with a short preview of
    its latest successful reply (or its last question when it has none)."""
    async with get_conn() as conn:
        cur = await conn.execute(
            """
            SELECT c.id, c.title, c.created_at, c.updated_at,
                   (SELECT COUNT(*) FROM chat_messages m WHERE m.conversation_id = c.id),
                   COALESCE(
                     (SELECT content FROM chat_messages m
                       WHERE m.conversation_id = c.id AND m.role = 'assistant' AND m.error = 0
                       ORDER BY m.id DESC LIMIT 1),
                     (SELECT content FROM chat_messages m
                       WHERE m.conversation_id = c.id AND m.role = 'user'
                       ORDER BY m.id DESC LIMIT 1),
                     '')
              FROM chat_conversations c
             ORDER BY c.updated_at DESC
             LIMIT ?
            """,
            (limit,),
        )
        rows = await cur.fetchall()
    return [
        {
            "id": r[0],
            "title": r[1],
            "created_at": r[2],
            "updated_at": r[3],
            "message_count": r[4],
            "preview": _chat_preview(r[5]),
        }
        for r in rows
    ]


async def get_chat_conversation(conversation_id: str) -> dict | None:
    """One conversation with every turn, oldest first; ``None`` if there is no such id."""
    async with get_conn() as conn:
        cur = await conn.execute(
            "SELECT id, title, created_at, updated_at FROM chat_conversations WHERE id = ?",
            (conversation_id,),
        )
        conv = await cur.fetchone()
        if conv is None:
            return None
        cur = await conn.execute(
            "SELECT id, role, content, error, created_at, period, sources FROM chat_messages "
            "WHERE conversation_id = ? ORDER BY id",
            (conversation_id,),
        )
        rows = await cur.fetchall()
    return {
        "id": conv[0],
        "title": conv[1],
        "created_at": conv[2],
        "updated_at": conv[3],
        "messages": [
            {
                "id": r[0],
                "role": r[1],
                "content": r[2],
                "error": bool(r[3]),
                "created_at": r[4],
                "period": json.loads(r[5]) if r[5] else None,
                "sources": json.loads(r[6]) if r[6] else [],
            }
            for r in rows
        ],
    }


async def rename_chat_conversation(conversation_id: str, title: str) -> bool:
    """Retitle a conversation, keeping its place in the list. ``True`` if it exists."""
    async with get_conn() as conn:
        cur = await conn.execute(
            "UPDATE chat_conversations SET title = ? WHERE id = ?", (title, conversation_id)
        )
        await conn.commit()
        return (cur.rowcount or 0) > 0


async def delete_chat_conversation(conversation_id: str) -> bool:
    """Delete a conversation and its turns. Returns ``True`` if it existed."""
    async with get_conn() as conn:
        cur = await conn.execute("DELETE FROM chat_conversations WHERE id = ?", (conversation_id,))
        await conn.commit()
        return (cur.rowcount or 0) > 0
