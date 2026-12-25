"""The search index in 2brn.db (#352)."""

import asyncio
import sqlite3
from contextlib import closing
from datetime import UTC, datetime, timedelta

import numpy as np
import pytest

from brn_daemon import db as brn_db
from brn_daemon import main, search_index
from brn_daemon.chat_dates import Period
from brn_daemon.config import Config, save_config
from brn_daemon.db import get_conn, get_db_path, init_db
from brn_daemon.inference import clone_activity
from brn_daemon.purge import purge_old_captures
from brn_daemon.search_index import DISTANCE_CUTOFF, MODEL_ID, SearchIndex
from brn_daemon.timeutil import DB_TS_FMT

CLOSE, CLOSER, UNRELATED = [0.8, 0.6], [0.96, 0.28], [0.0, 1.0]


def _utc(*local: int) -> str:
    return datetime(*local).astimezone(UTC).strftime(DB_TS_FMT)


async def _capture(app: str | None, ts: str) -> int:
    async with get_conn() as conn:
        cur = await conn.execute(
            "INSERT INTO captures (captured_at, app_name, trigger) VALUES (?, ?, 'heartbeat')",
            (ts, app),
        )
        await conn.commit()
    return cur.lastrowid


async def _activity(
    summary: str, ts: str = "2026-12-07T09:00:00.000000", app: str | None = "Code", category="work"
) -> int:
    """An activity as the inference queue stores it, not indexed yet. Returns its capture's id."""
    capture_id = await _capture(app, ts)
    async with get_conn() as conn:
        cur = await conn.execute(
            "INSERT INTO activities (capture_id, started_at, summary, task_category, productivity_state) "
            "VALUES (?, ?, ?, ?, 'focused')",
            (capture_id, ts, summary, category),
        )
        await conn.execute("UPDATE activities SET vector_id = id WHERE id = ?", (cur.lastrowid,))
        await conn.commit()
    return capture_id


async def _repeat(source: int, ts: str) -> int:
    """The same screen seen again: a copy that shares the vector. Returns its capture's id."""
    capture_id = await _capture("Code", ts)
    async with get_conn() as conn:
        await clone_activity(conn, source_capture_id=source, capture_id=capture_id, started_at=ts)
    return capture_id


async def _shared_note(text: str, title: str | None = None, url: str | None = None) -> int:
    async with get_conn() as conn:
        cur = await conn.execute(
            "INSERT INTO shared_notes (title, text, source_url, created_at) VALUES (?, ?, ?, ?)",
            (title, text, url, _utc(2026, 12, 7, 9)),
        )
        await conn.commit()
    return cur.lastrowid


async def _rows(sql: str) -> list:
    async with get_conn() as conn:
        return [tuple(row) for row in await conn.execute_fetchall(sql)]


@pytest.fixture
async def index(tmp_home, search_model) -> SearchIndex:
    await init_db()
    return SearchIndex(search_model)


# ── Searching ────────────────────────────────────────────────────────────────

DAY_8, DAY_9 = datetime(2026, 6, 8), datetime(2026, 6, 9)
ONE_DAY = timedelta(days=1)


@pytest.mark.parametrize(
    "period,categories,expected",
    [
        (None, None, ["answered email", "wrote code", "wrote more code"]),
        (Period(DAY_8, DAY_8 + ONE_DAY), None, ["answered email", "wrote code"]),
        (Period(DAY_8, DAY_9 + ONE_DAY), None, ["answered email", "wrote code", "wrote more code"]),
        (Period(DAY_8, DAY_8 + timedelta(hours=12)), None, ["wrote code"]),
        (None, ["work"], ["wrote code", "wrote more code"]),
        (Period(DAY_8, DAY_8 + ONE_DAY), ["work"], ["wrote code"]),
        (
            Period(DAY_8, DAY_8 + ONE_DAY),
            ["work", "communication"],
            ["answered email", "wrote code"],
        ),
    ],
)
async def test_filters_find_the_right_activities_and_never_2brn_itself(
    index, period, categories, expected
):
    await _activity("wrote code", _utc(2026, 6, 8, 0, 0))
    await _activity("answered email", _utc(2026, 6, 8, 23, 59), app=None, category="communication")
    await _activity("wrote more code", _utc(2026, 6, 9, 9, 0))
    await _activity("read the 2brn dashboard", _utc(2026, 6, 8, 10, 0), app="2BRN")
    await index.fill()
    assert sorted(e.text for e in await index.search("q", period, categories)) == expected


async def test_a_repeated_capture_is_found_on_its_own_day(index):
    first = await _activity("wrote code", _utc(2026, 6, 8, 9, 0))
    again = await _repeat(first, _utc(2026, 6, 9, 15, 30))
    await index.fill()

    def found(entries):
        return [(e.start, e.capture_id) for e in entries]

    assert found(await index.search("q", Period(DAY_8, DAY_8 + ONE_DAY))) == [
        (datetime(2026, 6, 8, 9, 0), first)
    ]
    assert found(await index.search("q", Period(DAY_9, DAY_9 + ONE_DAY))) == [
        (datetime(2026, 6, 9, 15, 30), again)
    ]
    assert found(await index.search("q")) == [(datetime(2026, 6, 9, 15, 30), again)], (
        "once, the latest"
    )


async def test_results_are_the_closest_first_without_unrelated_ones(index, search_model):
    search_model.vectors = {
        "q": [1.0, 0.0],
        "close": CLOSE,
        "closer": CLOSER,
        "unrelated": UNRELATED,
    }
    for text in ("close", "unrelated", "closer"):
        await _activity(text)
        await _shared_note(text)
    await index.fill()
    assert [(e.kind, e.text) for e in await index.search("q")] == [
        ("activity", "closer"),
        ("activity", "close"),
        ("note", "closer"),
        ("note", "close"),
    ]


async def test_an_entry_says_what_chat_shows(index):
    await _activity("wrote code", _utc(2026, 12, 7, 9, 0))
    async with get_conn() as conn:
        await conn.execute(
            "UPDATE activities SET app_name_override = 'My editor', task_category = 'learning'"
        )
        await conn.commit()
    await _shared_note("a page", None, "https://example.com")
    await index.set_joplin_chunks({"joplin-n1-0": ("", "Work", "a chunk")})
    await index.fill()
    activity, *notes = await index.search("q")
    assert (activity.title, activity.detail) == ("My editor", "learning, focused")
    assert sorted((n.title, n.detail, n.text, n.start) for n in notes) == [
        ("Shared note", "https://example.com", "a page", datetime(2026, 12, 7, 9, 0)),
        ("untitled note", "Work", "a chunk", None),
    ]


async def test_the_search_is_exact_over_many_batches(index, search_model, monkeypatch):
    monkeypatch.setattr(search_index, "READ_BATCH", 7)
    vectors = np.random.default_rng(1).normal(size=(100, 4)).astype(np.float32)
    vectors /= np.linalg.norm(vectors, axis=1, keepdims=True)
    question = vectors[0]
    search_model.vectors = {"q": question.tolist()} | {
        str(i): v.tolist() for i, v in enumerate(vectors)
    }
    for i in range(100):
        await _activity(str(i))
    await index.fill()

    distances = 1 - vectors @ question
    expected = [str(i) for i in np.argsort(distances)[:10] if distances[i] <= DISTANCE_CUTOFF]
    assert len(expected) == 10
    assert [e.text for e in await index.search("q")] == expected


async def test_a_purge_during_a_search_does_not_break_it(index, monkeypatch):
    await _activity("wrote code")
    await index.fill()
    closest = search_index._closest

    def purged_meanwhile(*args):
        found = closest(*args)
        with closing(sqlite3.connect(get_db_path())) as conn:
            conn.execute("DELETE FROM activities")
            conn.commit()
        return found

    monkeypatch.setattr(search_index, "_closest", purged_meanwhile)
    assert [e.text for e in await index.search("q")] == ["wrote code"]
    assert await index.search("q") == []


async def test_an_empty_index_finds_nothing(index):
    assert await index.search("q") == []


# ── Filling ──────────────────────────────────────────────────────────────────


async def test_fill_adds_what_is_missing_once(index, search_model):
    first = await _activity("wrote code")
    await _repeat(first, "2026-12-08T09:00:00.000000")
    await _activity("")  # nothing to embed
    await _shared_note("a page", "Title", "https://example.com")

    await asyncio.gather(index.fill(), index.fill())  # start-up and the button at the same time

    assert search_model.embedded == ["Title\na page\nhttps://example.com", "wrote code"]
    assert await index.counts() == {"activity_memories": 1, "note_memories": 1}


async def test_an_interrupted_fill_keeps_the_newest_and_resumes(
    index, search_model, monkeypatch, caplog
):
    monkeypatch.setattr(search_index, "EMBED_BATCH", 2)
    for i in range(5):
        await _activity(str(i))
    search_model.fail_after = 2
    await index.fill()
    assert "stopped early" in caplog.text
    assert await _rows("SELECT id FROM vectors ORDER BY id") == [(4,), (5,)]

    search_model.fail_after = None
    search_model.embedded.clear()
    await index.fill()
    assert sorted(search_model.embedded) == ["0", "1", "2"]


async def test_vectors_fill_their_pages(index, search_model):
    """Two of the search model's 384 numbers fit in a 4096-byte page. Added newest first,
    each would get a page of its own."""
    search_model.vectors = {str(i): [1.0] + [0.0] * 383 for i in range(100)}
    for i in range(100):
        await _activity(str(i))
    before = (await _rows("PRAGMA page_count"))[0][0]
    await index.fill()
    assert (await _rows("PRAGMA page_count"))[0][0] - before < 60


async def test_vectors_of_another_search_model_are_made_again(index, search_model, monkeypatch):
    await _activity("wrote code")
    await _shared_note("a page")
    await index.discard_other_models()  # a new or upgraded database: nothing to discard
    await index.fill()
    await index.discard_other_models()
    assert await index.counts() == {"activity_memories": 1, "note_memories": 1}

    monkeypatch.setattr(search_index, "MODEL_ID", "a-newer-model")
    search_model.default = [0.0, 0.0, 1.0]
    await index.discard_other_models()
    assert await index.counts() == {"activity_memories": 0, "note_memories": 0}
    await index.fill()
    assert len(await index.search("q")) == 2
    assert await _rows("SELECT id FROM search_model") == [("a-newer-model",)]


# ── Deleting ─────────────────────────────────────────────────────────────────


async def test_purge_deletes_the_vectors_no_activity_uses(index):
    old, recent = "2020-01-01T09:00:00.000000", datetime.now(UTC).strftime(DB_TS_FMT)
    await _activity("expired", old)
    still_seen = await _activity("seen again", old)
    await _repeat(still_seen, recent)
    await index.fill()
    assert await index.counts() == {"activity_memories": 2, "note_memories": 0}

    await purge_old_captures(months=12)

    assert [e.text for e in await index.search("q")] == ["seen again"]
    assert await index.counts() == {"activity_memories": 1, "note_memories": 0}


async def test_what_is_deleted_while_it_is_embedded_stays_deleted(index, search_model):
    await _activity("expired", "2020-01-01T09:00:00.000000")
    note_id = await _shared_note("deleted")

    async def delete_everything():
        await purge_old_captures(months=12)
        async with get_conn() as conn:
            await conn.execute("DELETE FROM shared_notes")
            await conn.commit()

    search_model.while_embedding = delete_everything
    await index.add_activities([(1, "expired")])
    await index.add_shared_note(note_id)
    assert await index.counts() == {"activity_memories": 0, "note_memories": 0}


# ── Upgrading from the separate Chroma index ─────────────────────────────────


async def test_starting_with_an_old_database_makes_it_searchable(
    tmp_home, search_model, monkeypatch
):
    with monkeypatch.context() as patch:
        patch.setattr(brn_db, "MIGRATIONS", brn_db.MIGRATIONS[:6])
        patch.setattr(brn_db, "SCHEMA_VERSION", 6)
        await init_db()
    async with get_conn() as conn:
        for capture_id, day, chroma_id in (
            (1, 8, "activity-1"),
            (2, 9, "activity-1"),
            (3, 9, None),
        ):
            ts = _utc(2026, 6, day, 9)
            await conn.execute(
                "INSERT INTO captures (id, captured_at, app_name) VALUES (?, ?, 'Code')",
                (capture_id, ts),
            )
            await conn.execute(
                "INSERT INTO activities (id, capture_id, started_at, summary, chroma_id) VALUES (?, ?, ?, ?, ?)",
                (
                    capture_id,
                    capture_id,
                    ts,
                    "wrote code" if chroma_id else "never indexed",
                    chroma_id,
                ),
            )
        await conn.execute(
            "INSERT INTO shared_notes (text, chroma_id, embedded, created_at) "
            "VALUES ('a page', 'shared-note-1', 1, '2026-06-08T09:00:00')"
        )
        await conn.commit()

    save_config(Config(paused=True))
    monkeypatch.setattr(main, "SearchModel", lambda: search_model)
    app = main.create_app()
    async with asyncio.timeout(30), main.lifespan(app):
        index = app.state.context.search_index
        while await index.counts() != {"activity_memories": 2, "note_memories": 1}:
            await asyncio.sleep(0.01)
        found = await index.search("q", Period(DAY_9, DAY_9 + ONE_DAY))
    assert await _rows("SELECT id, vector_id FROM activities ORDER BY id") == [
        (1, 1),
        (2, 1),
        (3, 3),
    ]
    assert await _rows("SELECT id FROM search_model") == [(MODEL_ID,)]
    assert sorted(search_model.embedded) == ["a page", "never indexed", "wrote code"]
    assert sorted((e.kind, e.text, e.capture_id) for e in found) == [
        ("activity", "never indexed", 3),
        ("activity", "wrote code", 2),
        ("note", "a page", None),
    ]


async def test_delete_all_data_does_not_wait_for_the_index(tmp_home, search_model, monkeypatch):
    await init_db()
    await _activity("wrote code")
    save_config(Config(paused=True))
    monkeypatch.setattr(main, "SearchModel", lambda: search_model)
    embedding = asyncio.Event()

    async def never_done():
        embedding.set()
        await asyncio.Event().wait()

    search_model.while_embedding = never_done
    app = main.create_app()
    async with asyncio.timeout(10), main.lifespan(app):
        await embedding.wait()
        app.state.context.wipe_on_shutdown = True
    assert not tmp_home.exists()
