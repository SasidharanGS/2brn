"""Tests for joplin_watcher.py — note embedding and change tracking."""

import asyncio
import sqlite3
from contextlib import closing
from pathlib import Path

import pytest

from brn_daemon import joplin_watcher, main, search_index
from brn_daemon.config import Config, save_config
from brn_daemon.db import get_conn, init_db
from brn_daemon.joplin_watcher import CHUNK_SIZE, _clean_body, _read_chunks, chunk_markdown
from brn_daemon.search_index import SearchIndex

# ── Pure-function tests ───────────────────────────────────────────────────────


def test_clean_body_strips_props_block():
    """_clean_body must remove the Joplin props block appended by migration."""
    body = "Some note content.\n\nid: abc123\nparent_id: xyz\ntype_: 1\n"
    result = _clean_body(body)
    assert result == "Some note content."


def test_clean_body_leaves_normal_body_untouched():
    body = "Normal markdown note.\n\nWith multiple paragraphs."
    assert _clean_body(body) == body


def test_clean_body_returns_original_when_fully_stripped():
    """If the entire body is a props block, return the original stripped text."""
    body = "id: abc\nparent_id: xyz\n"
    # _clean_body: if cleaned is empty, return body.strip()
    result = _clean_body(body)
    assert result  # not empty


def test_chunk_markdown_splits_long_text():
    """chunk_markdown must split text into chunks of at most CHUNK_SIZE words."""
    words = ["word"] * (CHUNK_SIZE * 2 + 10)
    text = " ".join(words)
    chunks = chunk_markdown(text)
    assert len(chunks) >= 2
    for chunk in chunks:
        assert len(chunk.split()) <= CHUNK_SIZE


def test_chunk_markdown_preserves_heading_boundaries():
    """chunk_markdown must split at headings when possible."""
    text = "# Section A\n\nContent A.\n\n## Section B\n\nContent B."
    chunks = chunk_markdown(text)
    assert any("Section A" in c for c in chunks)
    assert any("Section B" in c for c in chunks)


def test_chunk_markdown_returns_at_least_one_chunk():
    chunks = chunk_markdown("Short text.")
    assert len(chunks) == 1
    assert chunks[0] == "Short text."


def test_chunk_markdown_empty_returns_empty():
    assert chunk_markdown("") == []


# ── Indexing ─────────────────────────────────────────────────────────────────

LONG = " ".join(["word"] * (CHUNK_SIZE + 1))


class Joplin:
    """A made-up Joplin database."""

    def __init__(self, path: Path):
        self.path = path
        self.run("CREATE TABLE folders (id TEXT PRIMARY KEY, title TEXT)")
        self.run(
            "CREATE TABLE notes (id TEXT PRIMARY KEY, title TEXT, body TEXT, updated_time INT, "
            "parent_id TEXT, is_conflict INT DEFAULT 0, encryption_applied INT DEFAULT 0)"
        )
        self.run("INSERT INTO folders VALUES ('f1', 'Work')")

    def run(self, sql: str, *args) -> None:
        with closing(sqlite3.connect(self.path)) as conn:
            conn.execute(sql, args)
            conn.commit()

    def add(self, note_id: str, body: str | bytes, updated_time: int = 1000) -> None:
        self.run(
            "INSERT INTO notes (id, title, body, updated_time, parent_id) VALUES (?, ?, CAST(? AS TEXT), ?, 'f1')",
            note_id,
            f"Title {note_id}",
            body,
            updated_time,
        )


@pytest.fixture
def joplin(tmp_path_factory) -> Joplin:
    return Joplin(tmp_path_factory.mktemp("joplin") / "database.sqlite")


@pytest.fixture
async def index(tmp_home, search_model) -> SearchIndex:
    await init_db()
    return SearchIndex(search_model)


async def _sync(index: SearchIndex, joplin: Joplin) -> list[str]:
    """One look at the notes, as at every start and every minute. Returns what is in search."""
    await index.set_joplin_chunks(_read_chunks(joplin.path))
    async with get_conn() as conn:
        return [
            chunk_id
            for (chunk_id,) in await conn.execute_fetchall(
                "SELECT id FROM note_vectors ORDER BY id"
            )
        ]


async def test_notes_are_found_with_their_title_and_notebook(index, joplin):
    joplin.add("n1", "Hello world.")
    await _sync(index, joplin)
    assert [(e.title, e.detail, e.text) for e in await index.search("q")] == [
        ("Title n1", "Work", "# Title n1\n\nHello world."),
    ]


async def test_only_what_changed_is_embedded(index, joplin, search_model):
    joplin.add("n1", "one")
    joplin.add("n2", "two")
    await _sync(index, joplin)
    search_model.embedded.clear()
    await _sync(index, joplin)
    assert search_model.embedded == []

    # Not a newer time: a note synced from another device can be older than the last look.
    joplin.run("UPDATE notes SET body = 'changed' WHERE id = 'n1'")
    await _sync(index, joplin)
    assert search_model.embedded == ["# Title n1\n\nchanged"]
    assert sorted(e.text for e in await index.search("q")) == [
        "# Title n1\n\nchanged",
        "# Title n2\n\ntwo",
    ]


async def test_a_shorter_note_loses_its_leftover_chunks(index, joplin):
    joplin.add("n1", LONG)
    assert await _sync(index, joplin) == ["joplin-n1-0", "joplin-n1-1", "joplin-n1-2"]
    joplin.run("UPDATE notes SET body = 'short'")
    assert await _sync(index, joplin) == ["joplin-n1-0"]


@pytest.mark.parametrize(
    "sql",
    [
        "DELETE FROM notes WHERE id = 'n1'",
        "UPDATE notes SET deleted_time = 5000 WHERE id = 'n1'",
        "UPDATE notes SET is_conflict = 1 WHERE id = 'n1'",
        "UPDATE notes SET encryption_applied = 1 WHERE id = 'n1'",
        "UPDATE notes SET body = char(13, 10) || ' ' WHERE id = 'n1'",
    ],
    ids=["deleted", "in the trash", "conflict", "encrypted", "emptied"],
)
async def test_a_note_that_is_gone_leaves_search_and_the_others_stay(index, joplin, sql):
    joplin.run(
        "ALTER TABLE notes ADD COLUMN deleted_time INT NOT NULL DEFAULT 0"
    )  # since Joplin 3.0
    joplin.add("n1", "one")
    joplin.add("n2", "two")
    async with get_conn() as conn:
        await conn.execute(
            "INSERT INTO shared_notes (id, text, created_at) VALUES (1, 'a page', '2026-06-08T09:00:00')"
        )
        await conn.commit()
    await index.fill()
    assert await _sync(index, joplin) == ["joplin-n1-0", "joplin-n2-0", "shared-note-1"]
    joplin.run(sql)
    assert await _sync(index, joplin) == ["joplin-n2-0", "shared-note-1"]


async def test_an_interrupted_run_keeps_the_latest_and_resumes(index, joplin, search_model):
    for i in range(3):
        joplin.add(f"n{i}", "text", updated_time=i)
    search_model.fail_after = 2
    with pytest.raises(RuntimeError):
        await _sync(index, joplin)

    search_model.fail_after = None
    search_model.embedded.clear()
    assert await _sync(index, joplin) == ["joplin-n0-0", "joplin-n1-0", "joplin-n2-0"]
    assert search_model.embedded == ["# Title n0\n\ntext"]


async def test_another_search_model_indexes_every_note_again(
    index, joplin, search_model, monkeypatch
):
    joplin.add("n1", "one")
    await index.discard_other_models()
    await _sync(index, joplin)
    monkeypatch.setattr(search_index, "MODEL_ID", "a-newer-model")
    await index.discard_other_models()
    await _sync(index, joplin)
    assert search_model.embedded == ["# Title n1\n\none"] * 2


async def test_an_unreadable_database_keeps_the_notes_and_is_tried_again(
    index, joplin, monkeypatch, caplog
):
    joplin.add("n1", "one")
    await _sync(index, joplin)
    monkeypatch.setattr(joplin_watcher, "POLL_INTERVAL_SECONDS", 0.01)
    joplin.run("ALTER TABLE notes RENAME TO busy")
    async with asyncio.timeout(10):
        watching = asyncio.create_task(joplin_watcher.watch_joplin(index, joplin.path))
        while "indexing failed" not in caplog.text:
            await asyncio.sleep(0.01)
        assert (await index.counts())["note_memories"] == 1

        joplin.run("ALTER TABLE busy RENAME TO notes")
        joplin.add("n2", "two")
        while (await index.counts())["note_memories"] != 2:
            await asyncio.sleep(0.01)
    watching.cancel()


async def test_no_joplin_on_this_computer_is_said_once(index, tmp_path, caplog):
    await joplin_watcher.watch_joplin(index, tmp_path / "nope.sqlite")
    assert "Joplin DB not found" in caplog.text


async def test_the_daemon_indexes_at_start_and_stops_while_indexing(
    tmp_home, joplin, search_model, monkeypatch
):
    joplin.add("n1", "one")
    save_config(Config(paused=True, joplin_enabled=True, joplin_db_path=str(joplin.path)))
    monkeypatch.setattr(main, "SearchModel", lambda: search_model)
    embedding, stopped = asyncio.Event(), asyncio.Event()

    async def never_done():
        embedding.set()
        try:
            await asyncio.Event().wait()
        finally:
            stopped.set()

    search_model.while_embedding = never_done
    async with asyncio.timeout(10):
        async with main.lifespan(main.create_app()):
            await embedding.wait()
        await stopped.wait()
