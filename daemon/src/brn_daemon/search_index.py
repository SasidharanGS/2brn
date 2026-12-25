"""Search by meaning: one vector per activity summary and per note, stored in 2brn.db.

A search reads the vectors that match the filters and compares each of them with the
question. That is exact, and quick enough at this size to need no index or cache.
"""

import asyncio
import heapq
import logging
import sqlite3
from contextlib import closing

import numpy as np

from brn_daemon.capture_policy import OWN_APP_NAME
from brn_daemon.chat_context import Entry
from brn_daemon.chat_dates import Period
from brn_daemon.db import get_conn, get_db_path
from brn_daemon.search_model import MODEL_ID, SearchModel
from brn_daemon.timeutil import utc_to_local

logger = logging.getLogger(__name__)

# Cosine distance beyond which a search result is unrelated. Belongs to the search model:
# measured on real activity, 95% of answers were within 0.35 and the furthest was at 0.51.
DISTANCE_CUTOFF = 0.5
MAX_ACTIVITIES = 10
MAX_NOTES = 5

EMBED_BATCH = 256
READ_BATCH = 4096
VECTOR_TYPE = np.dtype("<f4")


def _to_blob(vector: list[float]) -> bytes:
    return np.array(vector, VECTOR_TYPE).tobytes()


def _closest(rows: sqlite3.Cursor, question: np.ndarray, count: int) -> list:
    """The ids of the `count` rows ``(id, vector)`` closest to the question, best first."""
    found: list[tuple[float, int | str]] = []
    while batch := rows.fetchmany(READ_BATCH):
        vectors = np.frombuffer(b"".join(row[1] for row in batch), VECTOR_TYPE).reshape(
            len(batch), -1
        )
        # The search model's vectors have length 1, so the dot product is the cosine.
        distances = (1 - vectors @ question).tolist()
        found = heapq.nsmallest(count, [*found, *zip(distances, (row[0] for row in batch))])
    return [row_id for distance, row_id in found if distance <= DISTANCE_CUTOFF]


def _search_activities(
    conn: sqlite3.Connection,
    question: np.ndarray,
    period: Period | None,
    categories: list[str] | None,
) -> list[Entry]:
    # 2brn's own window is left out, or chat answers by quoting its own screens (#381).
    matching = (
        "FROM activities a LEFT JOIN captures c ON c.id = a.capture_id "
        "WHERE COALESCE(c.app_name, '') != ? COLLATE NOCASE"
    )
    args = [OWN_APP_NAME]
    if period:
        matching += " AND a.started_at BETWEEN ? AND ?"
        args += period.utc_bounds()
    if categories:
        matching += f" AND a.task_category IN ({','.join('?' * len(categories))})"
        args += categories
    closest = _closest(
        conn.execute(
            f"SELECT id, vector FROM vectors WHERE id IN (SELECT a.vector_id {matching})", args
        ),
        question,
        MAX_ACTIVITIES,
    )
    entries = []
    for vector_id in closest:
        # Repeated captures share a vector: show the latest one that matches.
        app, summary, started_at, category, state, capture_id = conn.execute(
            "SELECT COALESCE(a.app_name_override, c.app_name), a.summary, a.started_at, "
            f"a.task_category, a.productivity_state, a.capture_id {matching} AND a.vector_id = ? "
            "ORDER BY a.started_at DESC LIMIT 1",
            [*args, vector_id],
        ).fetchone()
        entries.append(
            Entry(
                kind="activity",
                title=app or "unknown app",
                text=summary,
                start=utc_to_local(started_at),
                detail=", ".join(v for v in (category, state) if v),
                capture_id=capture_id,
            )
        )
    return entries


def _search_notes(conn: sqlite3.Connection, question: np.ndarray) -> list[Entry]:
    entries = []
    for note_id in _closest(
        conn.execute("SELECT id, vector FROM note_vectors"), question, MAX_NOTES
    ):
        title, notebook, text, timestamp = conn.execute(
            "SELECT title, notebook, text, timestamp FROM note_vectors WHERE id = ?",
            (note_id,),
        ).fetchone()
        entries.append(
            Entry(
                kind="note",
                title=title or "untitled note",
                text=text,
                start=utc_to_local(timestamp) if timestamp else None,
                detail=notebook,
            )
        )
    return entries


class SearchIndex:
    def __init__(self, model: SearchModel):
        self._model = model
        self._filling = asyncio.Lock()

    async def search(
        self,
        question: str,
        period: Period | None = None,
        categories: list[str] | None = None,
    ) -> list[Entry]:
        """The activities, then the notes, closest in meaning to the question. The filters
        apply to activities; notes are always searched in full."""
        vector = np.array(await self._model.embed_query(question), VECTOR_TYPE)

        def run() -> list[Entry]:
            with closing(sqlite3.connect(get_db_path())) as conn:
                conn.execute("BEGIN")  # one view of the data, whatever is deleted meanwhile
                return _search_activities(conn, vector, period, categories) + _search_notes(
                    conn, vector
                )

        return await asyncio.to_thread(run)

    async def add_activities(self, activities: list[tuple[int, str]]) -> None:
        """Index activities, given as ``(vector_id, summary)``."""
        vectors = await self._model.embed_batch([summary for _, summary in activities])
        # In order of id, or SQLite leaves half of every page empty.
        rows = sorted((vector_id, _to_blob(v)) for (vector_id, _), v in zip(activities, vectors))
        async with get_conn() as conn:
            # An activity purged while its text was being embedded must not come back.
            await conn.executemany(
                "INSERT OR REPLACE INTO vectors (id, vector) SELECT ?1, ?2 "
                "WHERE EXISTS (SELECT 1 FROM activities WHERE vector_id = ?1)",
                rows,
            )
            await conn.commit()

    async def add_shared_note(self, note_id: int) -> None:
        """Index a note shared from the phone, from its row in shared_notes."""
        async with get_conn() as conn:
            cur = await conn.execute(
                "SELECT title, text, source_url FROM shared_notes WHERE id = ?", (note_id,)
            )
            parts = await cur.fetchone() or ()
        vector = await self._model.embed("\n".join(p for p in parts if p))
        async with get_conn() as conn:
            # Copied from the row, so a note deleted meanwhile stays deleted.
            await conn.execute(
                "INSERT OR REPLACE INTO note_vectors (id, title, notebook, text, timestamp, vector) "
                "SELECT 'shared-note-' || id, COALESCE(title, 'Shared note'), COALESCE(source_url, ''), "
                "text, created_at, ? FROM shared_notes WHERE id = ?",
                (_to_blob(vector), note_id),
            )
            await conn.commit()

    async def set_joplin_chunks(self, chunks: dict[str, tuple[str, str, str]]) -> None:
        """Make these, ``{id: (title, notebook, text)}``, the only Joplin chunks in the index.
        Each one is saved as soon as it is embedded, so an interrupted run loses nothing."""
        async with get_conn() as conn:
            stored = {
                chunk_id: tuple(chunk)
                for chunk_id, *chunk in await conn.execute_fetchall(
                    "SELECT id, title, notebook, text FROM note_vectors WHERE id LIKE 'joplin-%'"
                )
            }
            gone = stored.keys() - chunks.keys()
            await conn.executemany(
                "DELETE FROM note_vectors WHERE id = ?", [(chunk_id,) for chunk_id in gone]
            )
            await conn.commit()
        changed = [chunk_id for chunk_id, chunk in chunks.items() if stored.get(chunk_id) != chunk]
        if gone or changed:
            logger.info("Joplin notes: removed %d chunks, adding %d", len(gone), len(changed))
        for chunk_id in changed:
            vector = await self._model.embed(chunks[chunk_id][2])
            async with get_conn() as conn:
                await conn.execute(
                    "INSERT OR REPLACE INTO note_vectors (id, title, notebook, text, vector) VALUES (?, ?, ?, ?, ?)",
                    (chunk_id, *chunks[chunk_id], _to_blob(vector)),
                )
                await conn.commit()

    async def discard_other_models(self) -> None:
        """Empty the index if another search model filled it: its vectors can't be compared
        with this one's. `fill` and the Joplin watcher then add everything again."""
        async with get_conn() as conn:
            cur = await conn.execute("SELECT 1 FROM search_model WHERE id = ?", (MODEL_ID,))
            if await cur.fetchone():
                return
            for table in ("vectors", "note_vectors", "search_model"):
                await conn.execute(f"DELETE FROM {table}")
            await conn.execute("INSERT INTO search_model (id) VALUES (?)", (MODEL_ID,))
            await conn.commit()

    async def fill(self) -> None:
        """Index every shared note and activity that isn't yet, newest activities first. Run
        at start-up (after an upgrade that is all of them) and by Settings → re-sync."""
        async with self._filling:
            async with get_conn() as conn:
                notes = [
                    note_id
                    for (note_id,) in await conn.execute_fetchall(
                        "SELECT id FROM shared_notes WHERE 'shared-note-' || id NOT IN (SELECT id FROM note_vectors)"
                    )
                ]
                activities = [
                    (vector_id, summary)
                    for vector_id, summary in await conn.execute_fetchall(
                        "SELECT vector_id, summary FROM activities "
                        "WHERE trim(summary) != '' AND vector_id NOT IN (SELECT id FROM vectors) "
                        "GROUP BY vector_id ORDER BY vector_id DESC"
                    )
                ]
            if not notes and not activities:
                return
            logger.info(
                "Search index: adding %d activities and %d notes", len(activities), len(notes)
            )
            try:
                for note_id in notes:
                    await self.add_shared_note(note_id)
                for i in range(0, len(activities), EMBED_BATCH):
                    await self.add_activities(activities[i : i + EMBED_BATCH])
            except Exception:
                logger.exception("Search index: stopped early; the rest is added at the next start")
            else:
                logger.info("Search index: up to date")

    async def counts(self) -> dict[str, int]:
        """How many vectors the index holds, for the debug panel."""
        async with get_conn() as conn:
            cur = await conn.execute(
                "SELECT (SELECT COUNT(*) FROM vectors), (SELECT COUNT(*) FROM note_vectors)"
            )
            activities, notes = await cur.fetchone() or (0, 0)
        return {"activity_memories": activities, "note_memories": notes}
