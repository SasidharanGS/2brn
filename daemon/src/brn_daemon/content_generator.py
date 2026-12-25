"""Shared helpers for journal and blog content generation.

Both JournalGenerator and BlogGenerator share identical DB access patterns.
This module provides them as standalone async functions to eliminate duplication.
"""

import logging
from datetime import UTC, datetime

from brn_daemon.db import get_conn
from brn_daemon.ocr import is_text_sparse
from brn_daemon.repository import UNCLASSIFIED_SQL
from brn_daemon.timeutil import local_day_bounds_utc

logger = logging.getLogger(__name__)


async def load_active_instruction_bodies() -> list[str]:
    """Return the body text of all enabled user instructions, ordered by creation."""
    try:
        async with get_conn() as conn:
            cur = await conn.execute(
                "SELECT body FROM user_instructions WHERE enabled = 1 ORDER BY created_at ASC"
            )
            rows = await cur.fetchall()
        return [r[0] for r in rows]
    except Exception:
        # Callers (journal, blog, chat) carry on without rules — but say why.
        logger.exception("Failed to load user instructions; continuing without them")
        return []


async def fetch_day_summaries(date_str: str) -> list[str]:
    """Return non-empty activity summaries for the given LOCAL calendar day.

    ``started_at`` is stored as naive UTC, so a local day maps to a UTC window
    offset by the user's timezone (see ``brn_daemon.timeutil``). Under UTC the
    bounds are the plain calendar-day strings.
    """
    lo, hi = local_day_bounds_utc(date_str)
    async with get_conn() as conn:
        cur = await conn.execute(
            "SELECT summary FROM activities "
            "WHERE started_at >= ? AND started_at <= ? "
            "AND summary IS NOT NULL AND summary != '' "
            "ORDER BY started_at",
            (lo, hi),
        )
        rows = await cur.fetchall()
    return condense_summaries([r[0] for r in rows])


# A summary repeated within this many of the last kept ones is dropped. An unchanged
# heartbeat capture clones its activity, summary and all, so a document left open
# repeats every heartbeat, and with several monitors the repeats interleave.
_REPEAT_WINDOW = 4
# Most lines a journal or blog prompt gets, so a busy day still fits a small local
# model's context window.
MAX_SUMMARIES = 200


def condense_summaries(summaries: list[str]) -> list[str]:
    """The day's summaries without heartbeat repeats, sampled evenly across the day
    (in order) if there are still more than ``MAX_SUMMARIES``."""
    kept: list[str] = []
    for summary in summaries:
        if summary not in kept[-_REPEAT_WINDOW:]:
            kept.append(summary)
    if len(kept) <= MAX_SUMMARIES:
        return kept
    step = len(kept) / MAX_SUMMARIES
    return [kept[int(i * step)] for i in range(MAX_SUMMARIES)]


async def is_entry_missing(table: str, date_str: str) -> bool:
    """Whether a past day has activities but no entry in ``table``, and nothing left to
    classify: an entry written before that would miss part of the day."""
    lo, hi = local_day_bounds_utc(date_str)
    async with get_conn() as conn:
        cur = await conn.execute(f"SELECT 1 FROM {table} WHERE date = ?", (date_str,))
        if await cur.fetchone():
            return False
        cur = await conn.execute(
            f"SELECT c.ocr_text {UNCLASSIFIED_SQL} AND c.captured_at >= ? AND c.captured_at <= ?",
            (lo, hi),
        )
        async for (text,) in cur:
            if not is_text_sparse(text):
                return False
    return bool(await fetch_day_summaries(date_str))


async def upsert_generated_content(
    table: str,
    date_str: str,
    content: str,
) -> None:
    """Insert or update generated content for a date, respecting user edits.

    Works for both 'journals' and 'blog_posts' tables — both have identical
    column layouts: (date TEXT UNIQUE, content TEXT, generated_at TEXT,
    edited_by_user INTEGER).
    """
    now = datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%S.%f")
    async with get_conn() as conn:
        await conn.execute(
            f"""INSERT INTO {table} (date, content, generated_at, edited_by_user)
                VALUES (?, ?, ?, 0)
                ON CONFLICT(date) DO UPDATE SET
                  content = excluded.content,
                  generated_at = excluded.generated_at
                WHERE edited_by_user = 0""",
            (date_str, content, now),
        )
        await conn.commit()
