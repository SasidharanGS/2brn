"""Keeps the notes of the Joplin app in the search index, reading Joplin's own database.

The notes are split into chunks again every minute and compared with the chunks in the
index, so nothing has to record what was indexed, and an unchanged note costs next to nothing.
"""

import asyncio
import logging
import re
import sqlite3
from contextlib import closing
from pathlib import Path

from brn_daemon.search_index import SearchIndex

logger = logging.getLogger(__name__)

POLL_INTERVAL_SECONDS = 60
CHUNK_SIZE = 350  # words per chunk: about as much as the search model reads (512 tokens)

# Default Joplin SQLite path on macOS/Linux
DEFAULT_JOPLIN_DB = Path.home() / ".config" / "joplin-desktop" / "database.sqlite"

# Regex to strip the Joplin props block at the bottom of migrated notes
# (lines of the form "key: value" after the last blank line separator)
_PROPS_BLOCK_RE = re.compile(
    r"\n\n(?:(?:id|parent_id|created_time|updated_time|user_created_time|"
    r"user_updated_time|is_conflict|latitude|longitude|altitude|author|"
    r"source_url|is_todo|todo_due|todo_completed|source|source_application|"
    r"application_data|order|markup_language|is_shared|share_id|"
    r"conflict_original_id|master_key_id|user_data|deleted_time|"
    r"encryption_cipher_text|encryption_applied|type_): .*\n?)+$",
    re.MULTILINE,
)


def _clean_body(body: str) -> str:
    """Strip Joplin props block that may be present in migrated notes."""
    cleaned = _PROPS_BLOCK_RE.sub("", body).strip()
    return cleaned if cleaned else body.strip()


def chunk_markdown(text: str) -> list[str]:
    """Split markdown into ~CHUNK_SIZE-word chunks at heading then blank-line
    (paragraph) boundaries, preserving the original text — code fences, tables,
    lists and indentation stay intact instead of being collapsed to
    whitespace-separated words (which mangled them and hurt retrieval)."""
    sections = re.split(r"\n(?=#{1,3} )", text)
    chunks: list[str] = []
    buf: list[str] = []
    count = 0

    def flush() -> None:
        nonlocal buf, count
        joined = "\n\n".join(buf).strip()
        if joined:
            chunks.append(joined)
        buf, count = [], 0

    for section in sections:
        for para in re.split(r"\n\s*\n", section):
            pwords = para.split()
            if len(pwords) > CHUNK_SIZE:
                # A single oversized paragraph (e.g. a long unbroken run): flush
                # what's buffered, then hard word-split it so no chunk exceeds
                # the embedding budget.
                flush()
                for i in range(0, len(pwords), CHUNK_SIZE):
                    piece = " ".join(pwords[i : i + CHUNK_SIZE])
                    if piece.strip():
                        chunks.append(piece)
                continue
            if buf and count + len(pwords) > CHUNK_SIZE:
                flush()
            buf.append(para)
            count += len(pwords)
    flush()
    return chunks or ([text[:2000]] if text.strip() else [])


def _read_chunks(db_path: Path) -> dict[str, tuple[str, str, str]]:
    """Every chunk to search, as ``{id: (title, notebook, text)}``, the latest notes first."""
    chunks = {}
    with closing(sqlite3.connect(f"file:{db_path}?mode=ro", uri=True)) as conn:
        conn.row_factory = sqlite3.Row
        # Otherwise one damaged note stops all of them, with its text in the error.
        conn.text_factory = lambda raw: raw.decode(errors="replace")
        for note in conn.execute(
            "SELECT n.*, f.title AS notebook FROM notes n LEFT JOIN folders f ON n.parent_id = f.id "
            "WHERE n.is_conflict = 0 AND n.encryption_applied = 0 AND trim(n.body, char(9, 10, 13, 32)) != '' "
            "ORDER BY n.updated_time DESC"
        ):
            if (
                "deleted_time" in note.keys() and note["deleted_time"]
            ):  # in the trash, since Joplin 3.0
                continue
            title, body = note["title"].strip(), _clean_body(note["body"])
            # The title is searched with the first chunk.
            for i, text in enumerate(chunk_markdown(f"# {title}\n\n{body}" if title else body)):
                chunks[f"joplin-{note['id']}-{i}"] = (title, note["notebook"] or "", text)
    return chunks


async def watch_joplin(search_index: SearchIndex, db_path: Path) -> None:
    """Index the notes now, then every change to them, until cancelled."""
    if not db_path.exists():
        logger.warning("Joplin DB not found at %s — its notes are not indexed", db_path)
        return
    while True:
        try:
            await search_index.set_joplin_chunks(await asyncio.to_thread(_read_chunks, db_path))
        except Exception:
            logger.exception(
                "Joplin notes: indexing failed; trying again in %d s", POLL_INTERVAL_SECONDS
            )
        await asyncio.sleep(POLL_INTERVAL_SECONDS)
