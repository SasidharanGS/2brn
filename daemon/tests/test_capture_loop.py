"""Capture-pipeline plumbing: what touches the disk/executor, OCR reuse, and the
per-capture classification routing.

The keep/skip policy itself is covered in test_capture_policy.py.
"""

import asyncio
import itertools
import threading
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from PIL import Image

from brn_daemon.capture_pipeline import (
    CaptureRecorder,
    MonitorMemo,
    SparseMemo,
    save_screenshot_off_loop,
)
from brn_daemon.capture_policy import Frame, KeptFrame

_IMG = Image.new("RGB", (64, 64), color=0)

READABLE = "plenty of readable text extracted from this screen"


def _kept(
    monitor_idx: int = 1,
    unchanged: bool = False,
    app_name: str = "Code",
    window_title: str = "window",
) -> KeptFrame:
    frame = Frame(
        monitor_index=monitor_idx,
        image=_IMG,
        monitor_rect={"left": 0, "top": 0},
        app_name=app_name,
        window_title=window_title,
    )
    return KeptFrame(frame=frame, trigger="heartbeat", phash="0" * 16, unchanged=unchanged)


# ── ocr_kept_frames: reuse for unchanged heartbeats ─────────────────────────


async def test_unchanged_heartbeat_reuses_memoised_ocr():
    rec = CaptureRecorder()
    rec.ocr_memos = {1: MonitorMemo(capture_id=7, ocr_text="hello world")}
    with patch("brn_daemon.capture_pipeline.extract_text") as mock_ocr:
        results = await rec.ocr_kept_frames(asyncio.get_running_loop(), [_kept(unchanged=True)])
    assert results == [("hello world", True)]
    mock_ocr.assert_not_called()


async def test_changed_frame_gets_fresh_ocr():
    rec = CaptureRecorder()
    rec.ocr_memos = {1: MonitorMemo(capture_id=7, ocr_text="stale")}
    with patch("brn_daemon.capture_pipeline.extract_text", return_value="fresh text") as mock_ocr:
        results = await rec.ocr_kept_frames(asyncio.get_running_loop(), [_kept(unchanged=False)])
    assert results == [("fresh text", False)]
    mock_ocr.assert_called_once()


async def test_unchanged_frame_without_memo_falls_back_to_fresh_ocr():
    """First heartbeat after daemon start has nothing to reuse."""
    rec = CaptureRecorder()
    with patch("brn_daemon.capture_pipeline.extract_text", return_value="fresh text"):
        results = await rec.ocr_kept_frames(asyncio.get_running_loop(), [_kept(unchanged=True)])
    assert results == [("fresh text", False)]


async def test_mixed_batch_preserves_frame_order():
    rec = CaptureRecorder()
    rec.ocr_memos = {1: MonitorMemo(capture_id=7, ocr_text="cached")}
    kept = [_kept(1, unchanged=True), _kept(2, unchanged=False)]
    with patch("brn_daemon.capture_pipeline.extract_text", return_value="fresh"):
        results = await rec.ocr_kept_frames(asyncio.get_running_loop(), kept)
    assert results == [("cached", True), ("fresh", False)]


async def test_save_screenshot_offloaded_to_executor(tmp_home):
    """save_screenshot must run via run_in_executor, not on the loop."""
    executor_funcs = []
    loop = asyncio.get_running_loop()
    original_run = loop.run_in_executor

    def tracking_run(executor, fn, *args):
        name = getattr(fn, "__name__", None) or "unknown"
        executor_funcs.append(name)
        return original_run(executor, fn, *args)

    with patch.object(loop, "run_in_executor", side_effect=tracking_run):
        with patch("brn_daemon.capture_pipeline.save_screenshot", return_value="/tmp/fake.jpg"):
            await save_screenshot_off_loop(loop, _IMG, key=None, monitor_index=1)

    assert "save_screenshot" in executor_funcs


# ── CaptureRecorder.record: classification routing ──────────────────────────


def _queue() -> MagicMock:
    queue = MagicMock()
    queue.enqueue = AsyncMock()
    return queue


async def _seed_classified_capture(db, summary: str = "Watching a film") -> int:
    """A capture that already has an activity — a valid clone source."""
    cur = await db.execute(
        "INSERT INTO captures (captured_at, app_name) VALUES ('2026-06-12T09:00:00', 'VLC')"
    )
    await db.commit()
    capture_id = cur.lastrowid
    await db.execute(
        "INSERT INTO activities (capture_id, started_at, summary, task_category) "
        "VALUES (?, '2026-06-12T09:00:00', ?, 'play')",
        (capture_id, summary),
    )
    await db.commit()
    return capture_id


async def _activity_count(db, *, exclude_capture: int | None = None) -> int:
    sql = "SELECT COUNT(*) FROM activities"
    if exclude_capture is not None:
        sql += f" WHERE capture_id != {exclude_capture}"
    cur = await db.execute(sql)
    return (await cur.fetchone())[0]


async def test_readable_text_goes_to_normal_inference(tmp_home, db):
    queue = _queue()
    rec = CaptureRecorder()

    await rec.record(db, queue, _kept(), "/tmp/x.jpg", READABLE, False)

    queue.enqueue.assert_awaited_once()
    assert queue.enqueue.await_args.args[3] == READABLE
    assert rec.ocr_memos[1].ocr_text == READABLE  # becomes the monitor's fresh root


async def test_sparse_with_metadata_queues_metadata_only_inference(tmp_home, db):
    queue = _queue()
    rec = CaptureRecorder()

    await rec.record(
        db,
        queue,
        _kept(app_name="VLC", window_title="movie.mp4"),
        "/tmp/x.jpg",
        "x7@",
        False,
    )

    queue.enqueue.assert_awaited_once()
    memo = rec.sparse_memos[1]
    assert (memo.app_name, memo.window_title) == ("VLC", "movie.mp4")


async def test_sparse_with_same_metadata_clones_instead_of_inferring(tmp_home, db):
    source_id = await _seed_classified_capture(db)
    queue = _queue()
    rec = CaptureRecorder()
    rec.sparse_memos = {
        1: SparseMemo(app_name="VLC", window_title="movie.mp4", capture_id=source_id)
    }

    await rec.record(
        db,
        queue,
        _kept(app_name="VLC", window_title="movie.mp4"),
        "/tmp/x.jpg",
        "x7@",
        False,
    )

    queue.enqueue.assert_not_awaited()
    assert await _activity_count(db, exclude_capture=source_id) == 1  # the clone
    assert rec.sparse_memos[1].capture_id == source_id  # root unchanged


async def test_sparse_with_new_metadata_reinfers(tmp_home, db):
    source_id = await _seed_classified_capture(db)
    queue = _queue()
    rec = CaptureRecorder()
    rec.sparse_memos = {1: SparseMemo(app_name="VLC", window_title="old.mp4", capture_id=source_id)}

    await rec.record(
        db,
        queue,
        _kept(app_name="VLC", window_title="new.mp4"),
        "/tmp/x.jpg",
        "x7@",
        False,
    )

    queue.enqueue.assert_awaited_once()
    assert rec.sparse_memos[1].window_title == "new.mp4"


async def test_sparse_memo_without_landed_activity_falls_back_to_inference(tmp_home, db):
    """If the memoised classification never landed, re-infer rather than leave a gap."""
    cur = await db.execute(
        "INSERT INTO captures (captured_at, app_name) VALUES ('2026-06-12T09:00:00', 'VLC')"
    )
    await db.commit()
    pending_id = cur.lastrowid  # capture with no activity row
    queue = _queue()
    rec = CaptureRecorder()
    rec.sparse_memos = {
        1: SparseMemo(app_name="VLC", window_title="movie.mp4", capture_id=pending_id)
    }

    await rec.record(
        db,
        queue,
        _kept(app_name="VLC", window_title="movie.mp4"),
        "/tmp/x.jpg",
        "x7@",
        False,
    )

    queue.enqueue.assert_awaited_once()
    assert rec.sparse_memos[1].capture_id != pending_id  # new root


async def test_sparse_without_metadata_stays_unclassified(tmp_home, db):
    queue = _queue()
    rec = CaptureRecorder()

    await rec.record(
        db,
        queue,
        _kept(app_name="", window_title=""),
        "/tmp/x.jpg",
        "x7@",
        False,
    )

    queue.enqueue.assert_not_awaited()
    assert await _activity_count(db) == 0
    cur = await db.execute("SELECT COUNT(*) FROM captures")
    assert (await cur.fetchone())[0] == 1  # still recorded


async def test_unchanged_heartbeat_clones_from_ocr_memo(tmp_home, db):
    source_id = await _seed_classified_capture(db)
    queue = _queue()
    rec = CaptureRecorder()
    rec.ocr_memos = {1: MonitorMemo(capture_id=source_id, ocr_text=READABLE)}

    await rec.record(db, queue, _kept(unchanged=True), "/tmp/x.jpg", READABLE, True)

    queue.enqueue.assert_not_awaited()
    assert await _activity_count(db, exclude_capture=source_id) == 1
    assert rec.ocr_memos[1].capture_id == source_id  # reuse must not shift the root


async def test_unchanged_heartbeat_without_landed_activity_falls_back(tmp_home, db):
    cur = await db.execute(
        "INSERT INTO captures (captured_at, app_name) VALUES ('2026-06-12T09:00:00', 'Code')"
    )
    await db.commit()
    pending_id = cur.lastrowid
    queue = _queue()
    rec = CaptureRecorder()
    rec.ocr_memos = {1: MonitorMemo(capture_id=pending_id, ocr_text=READABLE)}

    await rec.record(db, queue, _kept(unchanged=True), "/tmp/x.jpg", READABLE, True)

    queue.enqueue.assert_awaited_once()
    assert rec.ocr_memos[1].capture_id == pending_id  # root preserved for later clones


# ── save_kept_frames: an unchanged heartbeat shares the image (#405) ────────


async def _tick(db, rec: CaptureRecorder, item: KeptFrame, key: bytes | None = None) -> Path:
    """One capture-loop tick for one frame; returns the screenshot its row names."""
    loop = asyncio.get_running_loop()
    [path] = await rec.save_kept_frames(loop, [item], key=key)
    [(text, reused)] = await rec.ocr_kept_frames(loop, [item])
    await rec.record(db, _queue(), item, path, text, reused)
    cur = await db.execute("SELECT file_path FROM captures ORDER BY id DESC LIMIT 1")
    return Path((await cur.fetchone())[0])


@pytest.fixture
def fake_save(tmp_home, monkeypatch):
    """Numbered files instead of timestamps, which can repeat on Windows' coarse clock."""
    day = tmp_home / "screenshots" / "2026" / "06" / "01"
    day.mkdir(parents=True)
    numbers = itertools.count()

    def save(image, *, key, monitor_index):
        path = day / f"{next(numbers)}_m{monitor_index}.jpg{'.enc' if key else ''}"
        path.write_bytes(b"fake")
        return path

    monkeypatch.setattr("brn_daemon.capture_pipeline.save_screenshot", save)
    monkeypatch.setattr("brn_daemon.capture_pipeline.extract_text", lambda image: READABLE)


def _files(tmp_home) -> list[Path]:
    return sorted(p for p in (tmp_home / "screenshots").rglob("*") if p.is_file())


async def test_unchanged_heartbeats_share_one_screenshot(tmp_home, db, fake_save):
    rec = CaptureRecorder()
    first = await _tick(db, rec, _kept())
    assert await _tick(db, rec, _kept(unchanged=True)) == first
    assert await _tick(db, rec, _kept(unchanged=True)) == first
    assert _files(tmp_home) == [first]
    cur = await db.execute("SELECT COUNT(*) FROM captures")
    assert (await cur.fetchone())[0] == 3  # every heartbeat keeps its own row

    changed = await _tick(db, rec, _kept())
    assert changed != first
    assert await _tick(db, rec, _kept(unchanged=True)) == changed


async def test_each_monitor_shares_only_its_own_screenshot(tmp_home, db, fake_save):
    rec = CaptureRecorder()
    left, right = await _tick(db, rec, _kept(1)), await _tick(db, rec, _kept(2))
    loop = asyncio.get_running_loop()

    mixed = await rec.save_kept_frames(
        loop, [_kept(1), _kept(2, unchanged=True), _kept(3)], key=None
    )

    assert mixed[1] == right
    assert set(_files(tmp_home)) == {left, *mixed} and len({left, *mixed}) == 4


async def test_an_unchanged_heartbeat_saves_again_when_the_last_file_is_gone(
    tmp_home, db, fake_save
):
    rec = CaptureRecorder()
    first = await _tick(db, rec, _kept())
    first.unlink()
    assert (await _tick(db, rec, _kept(unchanged=True))).exists()


async def test_a_change_that_failed_to_record_does_not_leave_the_older_image_in_use(
    tmp_home, db, fake_save
):
    rec = CaptureRecorder()
    first = await _tick(db, rec, _kept())
    await rec.save_kept_frames(
        asyncio.get_running_loop(), [_kept()], key=None
    )  # then the tick fails

    # Unchanged from the screen that failed, not from the first one.
    assert await _tick(db, rec, _kept(unchanged=True)) != first


async def test_an_unchanged_heartbeat_never_shares_a_file_in_the_other_form(
    tmp_home, db, fake_save
):
    """Encryption switched while leaving existing files as they are."""
    rec = CaptureRecorder()
    plain = await _tick(db, rec, _kept())
    encrypted = await _tick(db, rec, _kept(unchanged=True), key=b"k" * 32)
    assert plain.name.endswith(".jpg") and encrypted.name.endswith(".jpg.enc")


async def test_the_capture_loop_writes_no_image_for_an_unchanged_heartbeat(
    tmp_home, db, fake_save, monkeypatch
):
    from brn_daemon import main as main_mod
    from brn_daemon.capture_policy import CapturePolicy
    from brn_daemon.config import load_config
    from brn_daemon.context import AppContext

    ticks = iter([[_kept()], [_kept(unchanged=True)]])

    def select(self, frames, phashes, now):
        try:
            return next(ticks)
        except StopIteration:
            raise asyncio.CancelledError from None

    monkeypatch.setattr(main_mod, "_grab_or_hold", AsyncMock(return_value=([], [])))
    monkeypatch.setattr(CapturePolicy, "next_tick_seconds", lambda self, now: 0)
    monkeypatch.setattr(CapturePolicy, "select", select)
    await asyncio.wait_for(
        main_mod._capture_loop(AppContext(), load_config(), _queue()), timeout=10
    )

    cur = await db.execute("SELECT file_path FROM captures")
    assert [Path(r[0]) for r in await cur.fetchall()] == _files(tmp_home) * 2


async def test_record_stores_the_monitor_name(tmp_home, db):
    rec = CaptureRecorder()
    named = KeptFrame(
        frame=Frame(
            monitor_index=2,
            image=_IMG,
            monitor_rect={"left": 0, "top": 0},
            app_name="Code",
            window_title="window",
            monitor_name="LG ULTRAFINE",
        ),
        trigger="heartbeat",
        phash="0" * 16,
        unchanged=False,
    )

    await rec.record(db, _queue(), named, "/tmp/x.jpg", READABLE, False)
    await rec.record(db, _queue(), _kept(), "/tmp/y.jpg", READABLE, False)

    cur = await db.execute("SELECT monitor_index, monitor_name FROM captures ORDER BY id")
    assert [tuple(r) for r in await cur.fetchall()] == [(2, "LG ULTRAFINE"), (1, None)]


# ── 2brn's own window isn't captured (#381) ─────────────────────────────────


async def test_only_monitors_labelled_with_another_app_reach_the_keep_policy(tmp_home, monkeypatch):
    """Monitor 1 shows 2brn; monitor 2 shows an editor with a 2brn window behind it."""
    from brn_daemon import main as main_mod
    from brn_daemon.capture_policy import CapturePolicy
    from brn_daemon.config import load_config
    from brn_daemon.context import AppContext
    from brn_daemon.db import init_db

    await init_db()
    left = {"left": 0, "top": 0, "width": 64, "height": 64}
    right = {"left": 64, "top": 0, "width": 64, "height": 64}
    labels = {0: ("2brn", "2brn"), 64: ("Code", "main.py")}
    offered: list = []

    def select(self, frames, phashes, now):
        offered.extend(frames)
        raise asyncio.CancelledError  # one tick is enough

    monkeypatch.setattr(
        main_mod, "_grab_or_hold", AsyncMock(return_value=([], [(1, _IMG, left), (2, _IMG, right)]))
    )
    monkeypatch.setattr(main_mod, "get_app_for_monitor", lambda rect, windows: labels[rect["left"]])
    monkeypatch.setattr(main_mod, "windows_on_monitor", lambda rect, windows: [("2brn", "2brn")])
    monkeypatch.setattr(main_mod, "monitor_names", lambda rects: [None for _ in rects])
    monkeypatch.setattr(CapturePolicy, "select", select)

    await asyncio.wait_for(
        main_mod._capture_loop(AppContext(), load_config(), MagicMock()), timeout=10
    )

    assert [(f.monitor_index, f.app_name) for f in offered] == [(2, "Code")]


# ── A slow grab (#248) ──────────────────────────────────────────────────────


async def test_a_slow_grab_leaves_the_event_loop_free_and_never_overlaps_another(
    tmp_home, monkeypatch
):
    from brn_daemon import main as main_mod
    from brn_daemon.capture_policy import CapturePolicy
    from brn_daemon.config import load_config
    from brn_daemon.context import AppContext
    from brn_daemon.db import init_db

    await init_db()
    loop = asyncio.get_running_loop()
    started, second = asyncio.Event(), asyncio.Event()
    release = threading.Event()
    calls: list[int] = []
    released: list[bool] = []

    def slow_grab():
        calls.append(1)
        loop.call_soon_threadsafe(started.set if len(calls) == 1 else second.set)
        released.append(release.wait(timeout=5))  # False: the event loop couldn't set it
        return []

    monkeypatch.setattr(main_mod, "get_windows_snapshot", lambda: [])
    monkeypatch.setattr(main_mod, "capture_all_monitors_with_rects", slow_grab)
    monkeypatch.setattr(CapturePolicy, "next_tick_seconds", lambda self, now: 0)

    capture_loop = asyncio.create_task(
        main_mod._capture_loop(AppContext(), load_config(), MagicMock())
    )
    await asyncio.wait_for(started.wait(), timeout=10)
    await asyncio.sleep(0.05)  # many ticks' worth: another grab would have started by now
    assert len(calls) == 1
    release.set()
    await asyncio.wait_for(second.wait(), timeout=10)  # and capture carries on
    capture_loop.cancel()
    await capture_loop

    assert released[0] is True


def test_own_window_is_matched_by_exact_name_in_any_case():
    from brn_daemon.capture_policy import is_own_window

    assert is_own_window("2brn") and is_own_window("2BRN")
    assert not is_own_window("2brn notes") and not is_own_window("")
