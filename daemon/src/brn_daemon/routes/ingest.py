"""Note ingestion for the mobile Share-sheet ("Save to 2brn").

A shared web page / text selection / note is persisted to the additive
``shared_notes`` table (so it can be listed on the phone) and added to the search
index (so chat finds it, like a Joplin note). Persistence is the guaranteed step;
indexing is best-effort, and the next start or re-sync adds what is missing.
"""

import logging

import aiosqlite
from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from brn_daemon.context import AppContext, get_context
from brn_daemon.db import get_conn
from brn_daemon.timeutil import utc_now_iso

logger = logging.getLogger(__name__)
router = APIRouter()

# Whether search can find the note; a column for a query on shared_notes.
_EMBEDDED = "EXISTS (SELECT 1 FROM note_vectors v WHERE v.id = 'shared-note-' || shared_notes.id) AS embedded"


class NoteIngestRequest(BaseModel):
    text: str = Field(min_length=1)
    title: str | None = None
    source_url: str | None = None
    tags: str | None = None
    # Idempotency key chosen by the client (the phone sends a UUID per capture). A
    # repeat post with the same key returns the existing note instead of a duplicate.
    client_id: str | None = Field(default=None, max_length=100)


class NoteIngestResponse(BaseModel):
    ok: bool
    id: int
    embedded: bool


class SharedNote(BaseModel):
    id: int
    title: str | None
    text: str
    source_url: str | None
    tags: str | None
    source: str
    embedded: bool
    created_at: str


async def _try_index_note(ctx: AppContext, note_id: int) -> bool:
    """Make a shared note searchable. Best-effort: the note is saved either way, and one
    that failed is tried again at the next start."""
    if ctx.search_index is None:
        return False
    try:
        await ctx.search_index.add_shared_note(note_id)
        return True
    except Exception:
        logger.exception("Failed to index shared note %d", note_id)
        return False


async def _note_for_client_id(
    conn: aiosqlite.Connection, client_id: str
) -> NoteIngestResponse | None:
    cur = await conn.execute(
        f"SELECT id, {_EMBEDDED} FROM shared_notes WHERE client_id = ?", (client_id,)
    )
    row = await cur.fetchone()
    return NoteIngestResponse(ok=True, id=row[0], embedded=bool(row[1])) if row else None


@router.post("/ingest/note", response_model=NoteIngestResponse)
async def ingest_note(body: NoteIngestRequest, ctx: AppContext = Depends(get_context)):
    text = body.text.strip()
    if not text:
        raise HTTPException(400, "text must not be empty")
    title = (body.title or "").strip() or None
    source_url = (body.source_url or "").strip() or None
    tags = (body.tags or "").strip() or None
    client_id = (body.client_id or "").strip() or None
    created_at = utc_now_iso()

    async with get_conn() as conn:
        # A retry of a push that already landed: hand back the note we have.
        if client_id and (existing := await _note_for_client_id(conn, client_id)):
            return existing
        try:
            cur = await conn.execute(
                "INSERT INTO shared_notes "
                "(title, text, source_url, tags, source, created_at, client_id) "
                "VALUES (?, ?, ?, ?, 'mobile-share', ?, ?)",
                (title, text, source_url, tags, created_at, client_id),
            )
            await conn.commit()
        except aiosqlite.IntegrityError:
            # A concurrent post with the same client_id inserted first (unique index).
            await conn.rollback()
            existing = await _note_for_client_id(conn, client_id) if client_id else None
            if existing is None:
                raise
            return existing
        note_id: int = cur.lastrowid  # type: ignore[assignment]

    embedded = await _try_index_note(ctx, note_id)
    return NoteIngestResponse(ok=True, id=note_id, embedded=embedded)


@router.get("/ingest/notes", response_model=list[SharedNote])
async def list_notes(limit: int = 50):
    limit = max(1, min(limit, 200))
    async with get_conn() as conn:
        conn.row_factory = aiosqlite.Row
        cur = await conn.execute(
            f"SELECT id, title, text, source_url, tags, source, created_at, {_EMBEDDED} "
            "FROM shared_notes ORDER BY created_at DESC, id DESC LIMIT ?",
            (limit,),
        )
        rows = await cur.fetchall()
    return [
        SharedNote(
            id=r["id"],
            title=r["title"],
            text=r["text"],
            source_url=r["source_url"],
            tags=r["tags"],
            source=r["source"],
            embedded=bool(r["embedded"]),
            created_at=r["created_at"],
        )
        for r in rows
    ]


@router.delete("/ingest/notes/{note_id}")
async def delete_note(note_id: int):
    async with get_conn() as conn:
        cur = await conn.execute("DELETE FROM shared_notes WHERE id = ?", (note_id,))
        if cur.rowcount == 0:
            raise HTTPException(404, "note not found")
        await conn.execute("DELETE FROM note_vectors WHERE id = ?", (f"shared-note-{note_id}",))
        await conn.commit()
    return {"ok": True}
