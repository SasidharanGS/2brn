import asyncio
import json
import logging
from functools import partial
from unittest.mock import AsyncMock, MagicMock, patch

import litellm
import pytest

from brn_daemon.inference import (
    InferenceQueue,
    InferenceResult,
    build_inference_prompt,
    clone_activity,
    parse_inference_response,
)


async def _insert_capture(
    conn,
    captured_at: str = "2026-06-12T10:00:00",
    ocr_text: str = "",
    app_name: str = "Code",
    window_title: str = "w",
) -> int:
    cur = await conn.execute(
        "INSERT INTO captures (captured_at, app_name, window_title, ocr_text) "
        "VALUES (?, ?, ?, ?)",
        (captured_at, app_name, window_title, ocr_text),
    )
    await conn.commit()
    return cur.lastrowid


async def test_clone_activity_copies_classification_to_new_capture(tmp_home, db):
    source_id = await _insert_capture(db)
    target_id = await _insert_capture(db, captured_at="2026-06-12T10:01:00")
    await db.execute(
        """INSERT INTO activities
           (capture_id, started_at, summary, tags, chroma_id, task_category,
            task_category_confidence, productivity_state, productivity_confidence,
            category_overridden_by_user, app_name_override)
           VALUES (?, '2026-06-12T10:00:00', 'Writing Python', '["coding"]', 'chroma-1',
                   'work', 0.9, 'focused', 0.8, 1, 'VS Code')""",
        (source_id,),
    )
    await db.commit()

    cloned = await clone_activity(
        db, source_capture_id=source_id, capture_id=target_id, started_at="2026-06-12T10:01:00"
    )

    assert cloned is True
    cur = await db.execute(
        """SELECT started_at, summary, tags, chroma_id, task_category,
                  productivity_state, category_overridden_by_user, app_name_override
           FROM activities WHERE capture_id = ?""",
        (target_id,),
    )
    row = await cur.fetchone()
    assert row == (
        "2026-06-12T10:01:00", "Writing Python", '["coding"]', "chroma-1",
        "work", "focused", 1, "VS Code",
    )


async def test_clone_activity_returns_false_when_source_has_no_activity(tmp_home, db):
    source_id = await _insert_capture(db)
    target_id = await _insert_capture(db, captured_at="2026-06-12T10:01:00")

    cloned = await clone_activity(
        db, source_capture_id=source_id, capture_id=target_id, started_at="2026-06-12T10:01:00"
    )

    assert cloned is False
    cur = await db.execute("SELECT COUNT(*) FROM activities WHERE capture_id = ?", (target_id,))
    assert (await cur.fetchone())[0] == 0


# ── backfill_unclassified ────────────────────────────────────────────────────

READABLE = "plenty of readable text extracted from this screen"


def _ts(**delta) -> str:
    from datetime import UTC, datetime, timedelta

    from brn_daemon.timeutil import DB_TS_FMT
    return (datetime.now(UTC) - timedelta(**delta)).strftime(DB_TS_FMT)


def _queue(tmp_home) -> InferenceQueue:
    return InferenceQueue(chat_fn=AsyncMock(), db_path_fn=lambda: str(tmp_home / "2brn.db"))


async def test_backfill_queues_readable_unclassified_captures(tmp_home, db):
    eligible = await _insert_capture(db, captured_at=_ts(hours=2), ocr_text=READABLE)

    queue = _queue(tmp_home)
    result = await queue.backfill_unclassified()

    assert result == {"queued": 1, "remaining": 0}
    item = queue._queue.get_nowait()
    assert item[0] == eligible
    assert item[3] == READABLE
    assert item[4] == await _captured_at(db, eligible)  # classified at capture time, not now


async def _captured_at(conn, capture_id: int) -> str:
    cur = await conn.execute("SELECT captured_at FROM captures WHERE id = ?", (capture_id,))
    return (await cur.fetchone())[0]


async def test_backfill_skips_sparse_classified_and_recent_captures(tmp_home, db):
    await _insert_capture(db, captured_at=_ts(hours=2), ocr_text="short")  # sparse
    classified = await _insert_capture(db, captured_at=_ts(hours=3), ocr_text=READABLE)
    await db.execute(
        "INSERT INTO activities (capture_id, started_at, summary) VALUES (?, ?, 'done')",
        (classified, _ts(hours=3)),
    )
    await db.commit()
    await _insert_capture(db, captured_at=_ts(minutes=2), ocr_text=READABLE)  # inside grace

    queue = _queue(tmp_home)
    result = await queue.backfill_unclassified()

    assert result == {"queued": 0, "remaining": 0}
    assert queue.queue_depth == 0


async def test_backfill_respects_spare_queue_capacity(tmp_home, db):
    from brn_daemon.inference import INFERENCE_QUEUE_MAX

    for hour in (5, 4, 3):
        await _insert_capture(db, captured_at=_ts(hours=hour), ocr_text=READABLE)

    queue = _queue(tmp_home)
    for _ in range(INFERENCE_QUEUE_MAX - 2):  # leave room for exactly 2
        queue._queue.put_nowait((0, "", "", "", None))

    result = await queue.backfill_unclassified()

    assert result == {"queued": 2, "remaining": 1}


async def test_backfill_queues_newest_first_whatever_the_age(tmp_home, db):
    newer = await _insert_capture(db, captured_at=_ts(hours=1), ocr_text=READABLE)
    older = await _insert_capture(db, captured_at=_ts(days=90), ocr_text=READABLE)

    queue = _queue(tmp_home)
    await queue.backfill_unclassified()

    assert [queue._queue.get_nowait()[0] for _ in range(2)] == [newer, older]

def test_build_prompt_includes_app_and_ocr():
    prompt = build_inference_prompt(
        app_name="Visual Studio Code",
        window_title="main.py — 2brn",
        ocr_text="def capture_screen():\n    pass"
    )
    assert "Visual Studio Code" in prompt
    assert "main.py" in prompt
    assert "def capture_screen" in prompt

def test_build_prompt_sparse_text_classifies_from_metadata_alone():
    prompt = build_inference_prompt(
        app_name="VLC", window_title="movie.mp4 — VLC", ocr_text="x7@"
    )
    assert "VLC" in prompt
    assert "movie.mp4" in prompt
    assert "x7@" not in prompt  # OCR noise must not read as screen content
    assert "window title alone" in prompt


def test_build_prompt_readable_text_includes_ocr():
    prompt = build_inference_prompt(
        app_name="Code", window_title="main.py", ocr_text="a" * 30
    )
    assert "OCR text:" in prompt
    assert "window title alone" not in prompt


def test_parse_valid_inference_response():
    raw = json.dumps({
        "summary": "User was writing Python code in VS Code.",
        "tags": ["coding", "python"],
        "task_category": "work",
        "task_category_confidence": 0.92,
        "productivity_state": "focused",
        "productivity_confidence": 0.88
    })
    result = parse_inference_response(raw)
    assert isinstance(result, InferenceResult)
    assert result.task_category == "work"
    assert result.productivity_state == "focused"
    assert "coding" in result.tags

def test_parse_handles_json_wrapped_in_markdown():
    raw = '```json\n{"summary":"test","tags":[],"task_category":"work","task_category_confidence":0.8,"productivity_state":"focused","productivity_confidence":0.7}\n```'
    result = parse_inference_response(raw)
    assert result.task_category == "work"

def test_parse_invalid_response_returns_none():
    assert parse_inference_response("not json at all") is None


def test_parse_non_object_json_returns_none():
    assert parse_inference_response('["work", "focused"]') is None

def test_parse_unknown_category_falls_back_to_other():
    raw = json.dumps({
        "summary": "unknown",
        "tags": [],
        "task_category": "INVALID_CATEGORY",
        "task_category_confidence": 0.5,
        "productivity_state": "focused",
        "productivity_confidence": 0.5
    })
    result = parse_inference_response(raw)
    assert result.task_category == "other"


def test_parse_response_with_app_name_override():
    raw = json.dumps({
        "summary": "User was watching a video.",
        "tags": ["youtube", "video"],
        "task_category": "play",
        "task_category_confidence": 0.95,
        "productivity_state": "chilling",
        "productivity_confidence": 0.9,
        "app_name": "YouTube"
    })
    result = parse_inference_response(raw)
    assert result.app_name_override == "YouTube"


def test_parse_response_without_app_name_override():
    raw = json.dumps({
        "summary": "User was writing code.",
        "tags": ["coding"],
        "task_category": "work",
        "task_category_confidence": 0.9,
        "productivity_state": "focused",
        "productivity_confidence": 0.85
    })
    result = parse_inference_response(raw)
    assert result.app_name_override is None


def test_parse_response_with_null_app_name_override():
    raw = json.dumps({
        "summary": "User was writing code.",
        "tags": ["coding"],
        "task_category": "work",
        "task_category_confidence": 0.9,
        "productivity_state": "focused",
        "productivity_confidence": 0.85,
        "app_name": None
    })
    result = parse_inference_response(raw)
    assert result.app_name_override is None


async def test_started_at_stored_without_timezone_offset(tmp_home, db):
    """started_at must be stored as naive UTC ISO string (no +00:00 suffix)."""
    from datetime import datetime

    import aiosqlite

    fake_result = type("R", (), {
        "summary": "test summary",
        "tags": ["test"],
        "task_category": "work",
        "task_category_confidence": 0.9,
        "productivity_state": "productive",
        "productivity_confidence": 0.9,
        "app_name_override": None,
    })()

    async def fake_chat(messages):
        return '{"summary": "test", "tags": [], "task_category": "work", "task_category_confidence": 0.9, "productivity_state": "productive", "productivity_confidence": 0.9}'

    # A real capture must exist: activities.capture_id is a FK and the daemon now
    # enforces foreign_keys (via get_conn), so a dangling capture_id is rejected.
    await db.execute(
        "INSERT INTO captures (captured_at, app_name) VALUES ('2024-01-01T08:00:00.000000', 'TestApp')"
    )
    await db.commit()

    from brn_daemon.inference import InferenceQueue
    with patch("brn_daemon.inference.parse_inference_response", return_value=fake_result):
        queue = InferenceQueue(db_path_fn=lambda: str(tmp_home / "2brn.db"), chat_fn=fake_chat)
        await queue._process_one(capture_id=1, app_name="TestApp", window_title="TestWin", ocr_text="hello")

    async with aiosqlite.connect(tmp_home / "2brn.db") as conn:
        cur = await conn.execute("SELECT started_at FROM activities LIMIT 1")
        row = await cur.fetchone()

    assert row is not None
    started_at = row[0]
    assert "+" not in started_at, f"started_at contains offset: {started_at!r}"
    dt = datetime.fromisoformat(started_at)
    assert dt.tzinfo is None, f"expected naive datetime, got: {dt}"


async def test_instructions_cache_is_used_on_second_call(tmp_home, db):
    """Second _load_instructions call within TTL must not re-query the DB."""
    import aiosqlite

    from brn_daemon.db import get_db_path
    from brn_daemon.inference import InferenceQueue

    async with aiosqlite.connect(get_db_path()) as conn:
        await conn.execute(
            "INSERT INTO user_instructions (title, body, enabled, created_at) VALUES (?, ?, 1, datetime('now'))",
            ("t", "do X"),
        )
        await conn.commit()

    async def fake_chat(msgs):
        return '{"summary":"s","tags":[],"task_category":"work","task_category_confidence":0.9,"productivity_state":"productive","productivity_confidence":0.9}'

    queue = InferenceQueue(db_path_fn=lambda: str(tmp_home / "2brn.db"), chat_fn=fake_chat)

    first = await queue._load_instructions()
    assert first == ["do X"]
    assert queue._instructions_cache == ["do X"]

    async with aiosqlite.connect(get_db_path()) as conn:
        await conn.execute("UPDATE user_instructions SET body = 'do Y'")
        await conn.commit()

    second = await queue._load_instructions()
    assert second == ["do X"], "Cache must shield second call within TTL"


async def test_invalidate_instructions_cache_forces_reload(tmp_home, db):
    """invalidate_instructions_cache() must cause next load to re-query DB."""
    import aiosqlite

    from brn_daemon.db import get_db_path
    from brn_daemon.inference import InferenceQueue

    async with aiosqlite.connect(get_db_path()) as conn:
        await conn.execute(
            "INSERT INTO user_instructions (title, body, enabled, created_at) VALUES (?, ?, 1, datetime('now'))",
            ("t", "do X"),
        )
        await conn.commit()

    async def fake_chat(msgs):
        return '{"summary":"s","tags":[],"task_category":"work","task_category_confidence":0.9,"productivity_state":"productive","productivity_confidence":0.9}'

    queue = InferenceQueue(db_path_fn=lambda: str(tmp_home / "2brn.db"), chat_fn=fake_chat)
    await queue._load_instructions()

    async with aiosqlite.connect(get_db_path()) as conn:
        await conn.execute("UPDATE user_instructions SET body = 'do Y'")
        await conn.commit()
    queue.invalidate_instructions_cache()

    result = await queue._load_instructions()
    assert result == ["do Y"], "After invalidation, fresh DB value must be returned"


async def test_process_one_embed_failure_activity_survives(tmp_home, db):
    """If embedding fails, the activity row must still exist in SQLite."""
    from brn_daemon.db import get_db_path

    chat_fn = AsyncMock(return_value='{"summary":"test","tags":[],"task_category":"work","task_category_confidence":0.9,"productivity_state":"productive","productivity_confidence":0.8}')

    mock_embed = MagicMock()
    mock_embed.embed_activity = AsyncMock(side_effect=RuntimeError("embed failed"))

    q = InferenceQueue(chat_fn=chat_fn, db_path_fn=get_db_path, embedding_service=mock_embed)

    await db.execute("INSERT INTO captures (captured_at, app_name) VALUES ('2024-01-01T10:00:00', 'TestApp')")
    await db.commit()
    cur = await db.execute("SELECT last_insert_rowid()")
    row = await cur.fetchone()
    capture_id = row[0]

    await q._process_one(capture_id, "TestApp", "Test Window", "some ocr text")

    cur = await db.execute("SELECT id, chroma_id FROM activities WHERE capture_id = ?", (capture_id,))
    activity = await cur.fetchone()
    assert activity is not None, "activity should exist even after embed failure"
    assert activity[1] is None, "chroma_id should be NULL after embed failure"


async def test_process_one_unreadable_reply_stores_no_activity(tmp_home, db):
    """An unreadable model reply must leave the capture unclassified (issue #294):
    no blank other/idle activity row, nothing re-enqueued, and only a backfill the
    user asks for tries it again.
    """
    from brn_daemon.db import get_db_path

    chat_fn = AsyncMock(return_value="Sure! The user is editing code in VSCodium.")
    q = InferenceQueue(chat_fn=chat_fn, db_path_fn=get_db_path)
    capture_id = await _insert_capture(db, captured_at=_ts(hours=1), ocr_text=READABLE)

    await q._process_one(capture_id, "VSCodium", "main.py", READABLE)

    cur = await db.execute("SELECT COUNT(*) FROM activities WHERE capture_id = ?", (capture_id,))
    assert (await cur.fetchone())[0] == 0
    assert q.queue_depth == 0, "a failed reply must not re-enqueue itself"
    assert q.failed_capture_ids == [capture_id]

    result = await q.backfill_unclassified()
    assert result["queued"] == 1


async def test_unreadable_reply_is_not_cloned_onto_heartbeat_captures(tmp_home, db):
    """With no activity on the source, clone_activity has nothing to copy, so a
    heartbeat capture of the same screen gets its own inference instead of a
    copied blank row.
    """
    from brn_daemon.db import get_db_path

    q = InferenceQueue(chat_fn=AsyncMock(return_value="not json"), db_path_fn=get_db_path)
    source_id = await _insert_capture(db, ocr_text=READABLE)
    await q._process_one(source_id, "VSCodium", "main.py", READABLE)
    heartbeat_id = await _insert_capture(db, captured_at="2026-06-12T10:01:00", ocr_text=READABLE)

    cloned = await clone_activity(
        db, source_capture_id=source_id, capture_id=heartbeat_id, started_at="2026-06-12T10:01:00"
    )

    assert cloned is False
    cur = await db.execute("SELECT COUNT(*) FROM activities")
    assert (await cur.fetchone())[0] == 0


async def test_heal_unembedded_re_embeds_null_chroma_id(tmp_home, db):
    """heal_unembedded must call embed_activity for activities with chroma_id IS NULL."""
    from brn_daemon.db import get_db_path

    await db.execute("INSERT INTO captures (captured_at, app_name) VALUES ('2024-01-01T10:00:00', 'App')")
    await db.commit()
    cur = await db.execute("SELECT last_insert_rowid()")
    capture_id = (await cur.fetchone())[0]

    await db.execute(
        "INSERT INTO activities (capture_id, started_at, summary, task_category, productivity_state) VALUES (?, '2024-01-01T10:00:00', 'did stuff', 'work', 'productive')",
        (capture_id,),
    )
    await db.commit()

    mock_embed = MagicMock()
    mock_embed.embed_activity = AsyncMock()

    q = InferenceQueue(chat_fn=AsyncMock(), db_path_fn=get_db_path, embedding_service=mock_embed)
    count = await q.heal_unembedded()

    assert count == 1
    mock_embed.embed_activity.assert_called_once()


async def test_process_one_uses_capture_time_for_started_at(tmp_home, db):
    """started_at must be the capture's own timestamp, not the inference time
    (review finding F-CORE-2): a queue backlog must not re-date activities to
    when they were processed.
    """
    from brn_daemon.db import get_db_path

    chat_fn = AsyncMock(return_value='{"summary":"s","tags":[],"task_category":"work","task_category_confidence":0.9,"productivity_state":"productive","productivity_confidence":0.8}')
    q = InferenceQueue(chat_fn=chat_fn, db_path_fn=get_db_path)

    captured_at = "2024-03-03T08:00:00.000000"
    await db.execute("INSERT INTO captures (captured_at, app_name) VALUES (?, 'App')", (captured_at,))
    await db.commit()
    capture_id = (await (await db.execute("SELECT last_insert_rowid()")).fetchone())[0]

    # captured_at omitted → must fall back to the capture row's own timestamp.
    await q._process_one(capture_id, "App", "Win", "ocr text")

    cur = await db.execute("SELECT started_at FROM activities WHERE capture_id = ?", (capture_id,))
    started_at = (await cur.fetchone())[0]
    assert started_at == captured_at, f"started_at should equal capture time, got {started_at!r}"


# ── backfill_unclassified(include_sparse=True) ───────────────────────────────


async def test_sparse_backfill_clones_from_matching_metadata(tmp_home, db):
    source = await _insert_capture(
        db, captured_at=_ts(hours=5), ocr_text=READABLE, app_name="VLC", window_title="movie.mp4"
    )
    await db.execute(
        "INSERT INTO activities (capture_id, started_at, summary, task_category) "
        "VALUES (?, ?, 'Watching a film', 'play')",
        (source, _ts(hours=5)),
    )
    await db.commit()
    target = await _insert_capture(
        db, captured_at=_ts(hours=2), ocr_text="x7@", app_name="VLC", window_title="movie.mp4"
    )

    queue = _queue(tmp_home)
    result = await queue.backfill_unclassified(include_sparse=True)

    assert result["sparse_cloned"] == 1
    assert result["sparse_queued"] == 0
    assert queue.queue_depth == 0  # no LLM call needed
    cur = await db.execute(
        "SELECT started_at, summary FROM activities WHERE capture_id = ?", (target,)
    )
    row = await cur.fetchone()
    assert row[0] == await _captured_at(db, target)  # clone keeps the capture's own time
    assert row[1] == "Watching a film"


async def test_sparse_backfill_enqueues_one_representative_per_group(tmp_home, db):
    oldest = await _insert_capture(
        db, captured_at=_ts(hours=6), ocr_text="x", app_name="VLC", window_title="movie.mp4"
    )
    for hour in (4, 2):
        await _insert_capture(
            db, captured_at=_ts(hours=hour), ocr_text="x", app_name="VLC", window_title="movie.mp4"
        )

    queue = _queue(tmp_home)
    result = await queue.backfill_unclassified(include_sparse=True)

    assert result["sparse_queued"] == 1
    assert result["sparse_deferred"] == 2
    assert queue.queue_depth == 1
    assert queue._queue.get_nowait()[0] == oldest  # oldest is the representative


async def test_sparse_backfill_second_pass_clones_after_representative_lands(tmp_home, db):
    rep = await _insert_capture(
        db, captured_at=_ts(hours=6), ocr_text="x", app_name="VLC", window_title="movie.mp4"
    )
    for hour in (4, 2):
        await _insert_capture(
            db, captured_at=_ts(hours=hour), ocr_text="x", app_name="VLC", window_title="movie.mp4"
        )

    queue = _queue(tmp_home)
    await queue.backfill_unclassified(include_sparse=True)  # pass 1: rep enqueued
    # Simulate the representative's inference landing
    await db.execute(
        "INSERT INTO activities (capture_id, started_at, summary, task_category) "
        "VALUES (?, ?, 'Watching a film', 'play')",
        (rep, _ts(hours=6)),
    )
    await db.commit()

    result = await queue.backfill_unclassified(include_sparse=True)  # pass 2

    assert result["sparse_cloned"] == 2
    assert result["sparse_queued"] == 0
    cur = await db.execute("SELECT COUNT(*) FROM activities")
    assert (await cur.fetchone())[0] == 3  # rep + 2 clones


async def test_sparse_backfill_skips_captures_without_metadata(tmp_home, db):
    await _insert_capture(
        db, captured_at=_ts(hours=2), ocr_text="x", app_name="", window_title=""
    )

    queue = _queue(tmp_home)
    result = await queue.backfill_unclassified(include_sparse=True)

    assert result == {
        "queued": 0, "remaining": 0,
        "sparse_cloned": 0, "sparse_queued": 0, "sparse_deferred": 0,
    }


async def test_backfill_default_response_has_no_sparse_keys(tmp_home, db):
    queue = _queue(tmp_home)
    result = await queue.backfill_unclassified()
    assert result == {"queued": 0, "remaining": 0}


async def test_heal_pass_stops_when_the_embedding_provider_is_down(tmp_home, db):
    """embed_activity swallows its own errors and reports False. A backlog bigger than
    one batch with the provider down must stop after one batch, not reselect the same
    rows for as long as the daemon runs (review D12)."""
    from brn_daemon.db import get_db_path

    await db.executemany(
        "INSERT INTO activities (started_at, summary, task_category, productivity_state) "
        "VALUES ('2024-01-01T10:00:00', 'did stuff', 'work', 'productive')",
        [()] * 250,
    )
    await db.commit()

    mock_embed = MagicMock()
    mock_embed.embed_activity = AsyncMock(return_value=False)
    q = InferenceQueue(chat_fn=AsyncMock(), db_path_fn=get_db_path, embedding_service=mock_embed)

    assert await q.heal_unembedded() == 0
    assert mock_embed.embed_activity.await_count == 200  # one batch, then stop


def test_parse_accepts_small_model_habits():
    """Capital letters and a comma-separated string of tags are still a classification."""
    from brn_daemon.inference import parse_inference_response
    result = parse_inference_response(
        'Here you go: {"summary": "Coding", "tags": "python, tests", "task_category": "Work", '
        '"productivity_state": "Focused"}')
    assert result is not None
    assert (result.tags, result.task_category, result.productivity_state) == (["python", "tests"], "work", "focused")


# ── catch_up ─────────────────────────────────────────────────────────────────

GOOD = '{"summary": "Coding", "task_category": "work", "productivity_state": "focused"}'


class _Provider:
    """A chat function that can be down, or reject captures by their text."""

    def __init__(self, down: bool = False):
        self.down = down
        self.asked: list[str] = []

    async def __call__(self, messages):
        text = messages[1]["content"]
        self.asked.append(text)
        if self.down:
            raise ConnectionError("provider down")
        if "forbidden" in text:
            exc = ValueError("filtered due to content policy")
            exc.status_code = 400
            raise exc
        return GOOD


@pytest.fixture
async def running(tmp_home, db):
    """Start a queue with its catch-up, as the daemon does; stopped after the test."""
    from brn_daemon.db import get_db_path
    tasks = []

    def start(provider):
        q = InferenceQueue(chat_fn=provider, db_path_fn=get_db_path)
        tasks.extend([asyncio.create_task(q.run()), asyncio.create_task(q.catch_up())])
        return q

    yield start
    for t in tasks:
        t.cancel()
    await asyncio.gather(*tasks, return_exceptions=True)


async def _until(check) -> None:
    async with asyncio.timeout(10):
        while not await check():
            await asyncio.sleep(0.01)


async def _classified(conn) -> int:
    return (await (await conn.execute("SELECT COUNT(*) FROM activities")).fetchone())[0]


async def test_catch_up_clears_a_backlog_larger_than_a_batch(running, db):
    from brn_daemon.inference import CATCH_UP_BATCH
    n = CATCH_UP_BATCH * 2 + 3
    for i in range(n):
        await _insert_capture(db, captured_at=_ts(days=40, minutes=i), ocr_text=READABLE)
    provider = _Provider()
    running(provider)

    async def done():
        return await _classified(db) == n
    await _until(done)
    assert len(provider.asked) == n


async def test_catch_up_tries_one_capture_while_the_provider_is_down(running, db, monkeypatch):
    for i in range(30):
        await _insert_capture(db, captured_at=_ts(hours=2, minutes=i), ocr_text=READABLE)
    provider = _Provider(down=True)
    q = running(provider)

    async def first_batch():
        return len(provider.asked) == 20
    await _until(first_batch)
    await asyncio.sleep(0.1)
    assert len(provider.asked) == 20  # then it rests
    q._wake_catch_up.set()

    async def probed():
        return len(provider.asked) == 21
    await _until(probed)
    await asyncio.sleep(0.1)
    assert len(provider.asked) == 21

    provider.down = False
    q._wake_catch_up.set()

    async def done():
        return await _classified(db) == 30
    await _until(done)


async def test_a_rejected_capture_is_sent_once_until_the_provider_changes(running, db, caplog):
    await _insert_capture(db, captured_at=_ts(hours=1), ocr_text="forbidden " + READABLE)
    await _insert_capture(db, captured_at=_ts(hours=2), ocr_text=READABLE)
    provider = _Provider()
    q = running(provider)

    async def settled():
        return await _classified(db) == 1 and len(provider.asked) == 2
    await _until(settled)
    q._wake_catch_up.set()
    await asyncio.sleep(0.1)
    assert len(provider.asked) == 2
    rejected = [r for r in caplog.records if "rejected by the provider" in r.message]
    assert len(rejected) == 1 and rejected[0].exc_info is None  # one line, no traceback

    await q.retry_rejected()

    async def asked_again():
        return len(provider.asked) == 3
    await _until(asked_again)


def _refusal() -> litellm.BadRequestError:
    return litellm.BadRequestError("private provider message", model="m", llm_provider="openai")


async def test_a_rejection_survives_a_restart(tmp_home, db, caplog):
    from brn_daemon.llm import chat_complete

    capture_id = await _insert_capture(db, captured_at=_ts(hours=2), ocr_text=READABLE)
    queue = _queue(tmp_home)
    queue.set_chat_fn(partial(chat_complete, provider_type="openai", base_url="", api_key="k",
                              model="m", extra_headers={}))
    with patch("brn_daemon.llm.litellm.acompletion", AsyncMock(side_effect=_refusal())) as provider, \
         patch("brn_daemon.llm.asyncio.sleep", AsyncMock()) as sleep:
        await queue._process_one(capture_id, "Code", "w", READABLE)
    assert (provider.await_count, sleep.await_count) == (1, 0)
    assert queue.failed_capture_ids == [capture_id]
    [warning] = [r for r in caplog.records
                 if r.name.startswith("brn_daemon.") and r.levelno >= logging.WARNING]
    assert warning.levelno == logging.WARNING and warning.exc_info is None
    assert warning.getMessage() == (
        f"Capture #{capture_id}: rejected by the provider: BadRequestError, HTTP 400")

    restarted = _queue(tmp_home)
    assert await restarted._queue_unclassified(20) == (0, 0)  # the catch-up leaves it alone
    assert (await restarted.backfill_unclassified())["queued"] == 1  # asked for by the user


async def test_a_capture_deleted_while_it_is_being_rejected(tmp_home, db, caplog):
    capture_id = await _insert_capture(db, captured_at=_ts(hours=2), ocr_text=READABLE)

    async def reject_after_delete(_messages):
        await db.execute("DELETE FROM captures WHERE id = ?", (capture_id,))
        await db.commit()
        raise _refusal()

    queue = _queue(tmp_home)
    queue.set_chat_fn(reject_after_delete)
    await queue._process_one(capture_id, "Code", "w", READABLE)
    assert f"Capture #{capture_id}: rejected by the provider" in caplog.text
    assert not any(r.exc_info for r in caplog.records)
    assert await (await db.execute("SELECT 1 FROM captures")).fetchone() is None


@pytest.mark.parametrize("error", [
    litellm.RateLimitError("temporary", model="m", llm_provider="openai"),  # 429
    litellm.ServiceUnavailableError("temporary", model="m", llm_provider="openai"),  # 503
    litellm.Timeout("temporary", model="m", llm_provider="openai"),
    TimeoutError(),
], ids=lambda e: type(e).__name__)
async def test_a_temporary_failure_is_tried_again(tmp_home, db, error):
    capture_id = await _insert_capture(db, captured_at=_ts(hours=2), ocr_text=READABLE)
    queue = _queue(tmp_home)
    queue.set_chat_fn(AsyncMock(side_effect=error))
    await queue._process_one(capture_id, "Code", "w", READABLE)

    restarted = _queue(tmp_home)
    assert await restarted._queue_unclassified(20) == (1, 1)
    assert restarted._queue.get_nowait()[0] == capture_id


async def test_a_capture_that_later_succeeds_is_no_longer_failed(tmp_home, db):
    capture_id = await _insert_capture(db, captured_at=_ts(hours=1), ocr_text=READABLE)
    queue = _queue(tmp_home)
    queue.set_chat_fn(AsyncMock(side_effect=[TimeoutError(), GOOD]))
    await queue._process_one(capture_id, "Code", "w", READABLE)
    assert queue.failed_capture_ids == [capture_id]
    await queue._process_one(capture_id, "Code", "w", READABLE)
    assert queue.failed_capture_ids == []


async def test_a_queued_capture_is_not_queued_twice(tmp_home, db):
    capture_id = await _insert_capture(db, captured_at=_ts(hours=1), ocr_text=READABLE)
    queue = _queue(tmp_home)
    await queue.enqueue(capture_id, "", "", READABLE)
    await queue.backfill_unclassified()
    assert queue.queue_depth == 1


def test_the_prompt_asks_only_for_what_is_used():
    """Every extra key costs a local model seconds per capture (#403)."""
    from brn_daemon.inference import _build_inference_system_prompt

    plain = _build_inference_system_prompt([])
    assert "confidence" not in plain and "app_name" not in plain
    with_rules = _build_inference_system_prompt(["classify YouTube as YouTube"])
    assert "app_name" in with_rules and "classify YouTube as YouTube" in with_rules
