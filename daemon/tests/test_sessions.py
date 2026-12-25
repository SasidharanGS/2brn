"""Tests for the sessionizer (sessions.py) and GET /sessions."""

from datetime import datetime, timedelta

import aiosqlite
import pytest
from httpx import ASGITransport, AsyncClient

from brn_daemon.db import get_db_path, init_db
from brn_daemon.sessions import (
    Block,
    SessionPolicy,
    compute_totals,
    overlap_pieces,
    sessionize,
)
from brn_daemon.timeutil import local_day_bounds_utc

T0 = datetime(2026, 5, 28, 10, 0, 0)
POLICY = SessionPolicy(capture_interval_seconds=60, gap_split_seconds=180)


def sample(
    offset_seconds: int,
    app: str = "Code",
    category: str = "work",
    state: str = "focused",
    summary: str | None = "coding",
    monitor: int = 1,
    monitor_name: str | None = None,
) -> dict:
    return {
        "started_at": (T0 + timedelta(seconds=offset_seconds)).isoformat(),
        "app_name": app,
        "task_category": category,
        "productivity_state": state,
        "summary": summary,
        "monitor_index": monitor,
        "monitor_name": monitor_name,
    }


# ── pure sessionize ─────────────────────────────────────────────────────────


def test_empty_input_yields_no_blocks():
    assert sessionize([], POLICY) == []


def test_single_sample_block_lasts_one_interval():
    [b] = sessionize([sample(0)], POLICY)
    assert b.start == T0
    assert b.end == T0 + timedelta(seconds=60)
    assert b.duration_seconds == 60
    assert b.sample_count == 1


def test_consecutive_same_app_and_category_merge():
    [b] = sessionize([sample(0), sample(60), sample(120)], POLICY)
    assert b.sample_count == 3
    assert b.duration_seconds == 180  # last sample + one interval


def test_app_change_splits_and_clamps_previous_end():
    blocks = sessionize([sample(0), sample(30, app="Safari")], POLICY)
    assert len(blocks) == 2
    # First block's tail (60s) is clamped to the next block's start (30s).
    assert blocks[0].end == T0 + timedelta(seconds=30)
    assert blocks[1].app_name == "Safari"


def test_category_change_splits_within_same_app():
    blocks = sessionize(
        [sample(0, app="Safari"), sample(60, app="Safari", category="play")], POLICY
    )
    assert len(blocks) == 2
    assert [b.task_category for b in blocks] == ["work", "play"]


def test_state_change_does_not_split_and_dominant_state_wins():
    [b] = sessionize(
        [
            sample(0, state="focused"),
            sample(60, state="distracted"),
            sample(120, state="focused"),
        ],
        POLICY,
    )
    assert b.sample_count == 3
    assert b.dominant_state == "focused"


def test_gap_below_threshold_does_not_split():
    [b] = sessionize([sample(0), sample(120)], POLICY)  # 120s < 180s
    assert b.sample_count == 2


def test_gap_above_threshold_splits():
    blocks = sessionize([sample(0), sample(240)], POLICY)  # 240s > 180s
    assert len(blocks) == 2
    assert blocks[0].end == T0 + timedelta(seconds=60)  # tail, not the gap


def test_monitors_form_independent_lanes():
    blocks = sessionize(
        [sample(0, monitor=1), sample(0, monitor=2, app="Slack", category="communication")],
        POLICY,
    )
    assert len(blocks) == 2
    assert {b.monitor_index for b in blocks} == {1, 2}


def test_range_end_clamps_block_tail():
    range_end = T0 + timedelta(seconds=30)
    [b] = sessionize([sample(0)], POLICY, range_end=range_end)
    assert b.end == range_end


def test_block_never_ends_before_last_observation():
    # range_end before the sample itself must not produce a negative block
    [b] = sessionize([sample(0)], POLICY, range_end=T0 - timedelta(seconds=10))
    assert b.end == b.start
    assert b.duration_seconds == 0


def test_summary_is_most_recent_non_empty():
    [b] = sessionize(
        [sample(0, summary="first"), sample(60, summary="latest"), sample(120, summary=None)],
        POLICY,
    )
    assert b.summary == "latest"


def test_block_takes_the_most_common_monitor_name():
    [b] = sessionize(
        [
            sample(0, monitor_name="LG ULTRAFINE"),
            sample(60, monitor_name=None),  # captured before names were recorded
            sample(120, monitor_name="LG ULTRAFINE"),
            sample(180, monitor_name="DELL U2720Q"),
        ],
        POLICY,
    )
    assert b.monitor_name == "LG ULTRAFINE"


def test_block_without_monitor_names_has_none():
    [b] = sessionize([sample(0), sample(60)], POLICY)
    assert b.monitor_name is None


def test_z_suffixed_timestamps_are_accepted():
    [b] = sessionize([{**sample(0), "started_at": T0.isoformat() + "Z"}], POLICY)
    assert b.start == T0


# ── totals (interval union) ─────────────────────────────────────────────────


def _block(start_s: int, end_s: int, category: str = "work", app: str = "Code") -> Block:
    return Block(
        start=T0 + timedelta(seconds=start_s),
        end=T0 + timedelta(seconds=end_s),
        monitor_index=1,
        monitor_name=None,
        app_name=app,
        task_category=category,
        dominant_state="focused",
        sample_count=1,
        summary=None,
    )


def test_totals_count_overlapping_monitors_once():
    # Two monitors active over the same hour: observed time is one hour.
    blocks = [_block(0, 3600), _block(0, 3600, category="communication", app="Slack")]
    totals = compute_totals(blocks)
    assert totals["observed_seconds"] == 3600
    assert totals["by_category"] == {"work": 3600, "communication": 3600}
    assert totals["by_app"] == {"Code": 3600, "Slack": 3600}


def test_totals_sum_disjoint_blocks():
    totals = compute_totals([_block(0, 60), _block(600, 720)])
    assert totals["observed_seconds"] == 180
    assert totals["by_category"]["work"] == 180


def test_totals_empty():
    assert compute_totals([]) == {
        "observed_seconds": 0,
        "by_category": {},
        "by_app": {},
    }


# ── overlap pieces (wall-clock apportioning across monitors) ────────────────


def _weighted(pieces) -> dict[str, float]:
    out: dict[str, float] = {}
    for b, start, end, weight in pieces:
        out[b.app_name] = out.get(b.app_name, 0.0) + (end - start).total_seconds() * weight
    return out


def test_overlap_pieces_single_lane_keeps_full_weight():
    blocks = [_block(0, 60), _block(60, 180, app="Slack")]
    pieces = overlap_pieces(blocks)
    assert all(weight == 1 for *_rest, weight in pieces)
    assert _weighted(pieces) == {"Code": 60, "Slack": 120}


def test_overlap_pieces_split_concurrent_time():
    # Code 0–600 on one monitor, Slack 300–600 on the other.
    blocks = [_block(0, 600), _block(300, 600, app="Slack")]
    weighted = _weighted(overlap_pieces(blocks))
    assert weighted == {"Code": 450, "Slack": 150}
    assert sum(weighted.values()) == compute_totals(blocks)["observed_seconds"]


def test_overlap_pieces_skip_gaps_and_empty_blocks():
    blocks = [_block(0, 60), _block(100, 100, app="Slack"), _block(600, 660)]
    pieces = overlap_pieces(blocks)
    assert _weighted(pieces) == {"Code": 120}
    assert overlap_pieces([]) == []


# ── GET /sessions route ─────────────────────────────────────────────────────


@pytest.fixture
async def sessions_client(tmp_home):
    from brn_daemon.main import create_app

    await init_db()
    lo, _hi = local_day_bounds_utc("2026-05-28")
    base = datetime.fromisoformat(lo) + timedelta(hours=10)

    async with aiosqlite.connect(get_db_path()) as conn:
        for i, (offset, app) in enumerate([(0, "Code"), (60, "Code"), (120, "Safari")], start=1):
            ts = (base + timedelta(seconds=offset)).isoformat()
            await conn.execute(
                "INSERT INTO captures (id, captured_at, app_name, trigger, monitor_index, monitor_name) "
                "VALUES (?, ?, ?, 'heartbeat', 1, ?)",
                (i, ts, app, "LG ULTRAFINE" if app == "Code" else None),
            )
            await conn.execute(
                "INSERT INTO activities (capture_id, started_at, summary, task_category, "
                "task_category_confidence, productivity_state, productivity_confidence) "
                "VALUES (?, ?, 'doing things', 'work', 0.9, 'focused', 0.9)",
                (i, ts),
            )
        await conn.commit()

    app = create_app()
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        yield client


async def test_sessions_route_groups_by_app(sessions_client):
    resp = await sessions_client.get("/sessions?date=2026-05-28")
    assert resp.status_code == 200
    data = resp.json()
    assert data["date"] == "2026-05-28"
    assert len(data["blocks"]) == 2  # Code (2 samples) | Safari (1 sample)
    code, safari = data["blocks"]
    assert code["app_name"] == "Code"
    assert code["sample_count"] == 2
    assert safari["app_name"] == "Safari"
    assert code["monitor_name"] == "LG ULTRAFINE"
    assert safari["monitor_name"] is None
    assert code["start"].endswith("Z") and code["end"].endswith("Z")
    assert data["totals"]["observed_seconds"] > 0
    assert "work" in data["totals"]["by_category"]


async def test_sessions_route_counts_each_capture_once(sessions_client):
    async with aiosqlite.connect(get_db_path()) as conn:
        await conn.execute(
            "INSERT INTO activities (capture_id, started_at, summary, task_category) "
            "SELECT capture_id, started_at, 'a second activity', 'work' FROM activities WHERE capture_id = 1"
        )
        await conn.commit()
    sessions = (await sessions_client.get("/sessions?date=2026-05-28")).json()
    captures = (await sessions_client.get("/captures?date=2026-05-28")).json()
    assert sessions["capture_count"] == len(captures) == 3


async def test_sessions_route_rejects_malformed_date(sessions_client):
    resp = await sessions_client.get("/sessions?date=not-a-date")
    assert resp.status_code == 400


async def test_sessions_route_empty_day(sessions_client):
    resp = await sessions_client.get("/sessions?date=2026-05-29")
    assert resp.status_code == 200
    data = resp.json()
    assert data["capture_count"] == 0
    assert data["blocks"] == []
    assert data["totals"]["observed_seconds"] == 0


# ── unclassified screen time (captures with no activity row) ────────────────


@pytest.fixture
async def unclassified_client(tmp_home):
    from brn_daemon.main import create_app

    await init_db()
    lo, _hi = local_day_bounds_utc("2026-05-28")
    base = datetime.fromisoformat(lo) + timedelta(hours=14)

    async with aiosqlite.connect(get_db_path()) as conn:
        # Two classified minutes of work in Code…
        for i, offset in enumerate([0, 60], start=1):
            ts = (base + timedelta(seconds=offset)).isoformat()
            await conn.execute(
                "INSERT INTO captures (id, captured_at, app_name, window_title, trigger, monitor_index) "
                "VALUES (?, ?, 'Code', 'editor', 'heartbeat', 1)",
                (i, ts),
            )
            await conn.execute(
                "INSERT INTO activities (capture_id, started_at, summary, task_category, "
                "productivity_state) VALUES (?, ?, 'coding', 'work', 'focused')",
                (i, ts),
            )
        # …then two captures with NO activity row (sparse text — e.g. video)
        for i, offset in enumerate([120, 180], start=3):
            ts = (base + timedelta(seconds=offset)).isoformat()
            await conn.execute(
                "INSERT INTO captures (id, captured_at, app_name, window_title, trigger, monitor_index, "
                "monitor_name) VALUES (?, ?, 'VLC', 'movie.mkv', 'heartbeat', 1, 'Built-in Retina Display')",
                (i, ts),
            )
        await conn.commit()

    app = create_app()
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        yield client


async def test_activityless_captures_become_unclassified_blocks(unclassified_client):
    resp = await unclassified_client.get("/sessions?date=2026-05-28")
    assert resp.status_code == 200
    data = resp.json()
    assert data["capture_count"] == 4  # with or without an activity
    assert len(data["blocks"]) == 2
    work, unclassified = data["blocks"]
    assert work["task_category"] == "work"
    assert unclassified["task_category"] == "unclassified"
    assert unclassified["app_name"] == "VLC"
    assert unclassified["summary"] == "movie.mkv"  # window title stands in
    assert unclassified["dominant_state"] is None
    assert unclassified["sample_count"] == 2
    assert unclassified["monitor_name"] == "Built-in Retina Display"
    assert "unclassified" in data["totals"]["by_category"]
    # Observed time covers the classified AND unclassified span
    assert data["totals"]["observed_seconds"] == 240
