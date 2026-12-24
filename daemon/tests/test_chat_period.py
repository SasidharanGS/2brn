"""Chat answers a dated question from that period's totals and timeline (#382)."""
import time
from datetime import UTC, date, datetime, timedelta
from unittest.mock import AsyncMock, MagicMock
from uuid import uuid4

import pytest
from httpx import ASGITransport, AsyncClient

from brn_daemon.chat import ChatService
from brn_daemon.chat_context import MAX_TIMELINE_ENTRIES, describe_period
from brn_daemon.chat_dates import Period, day_period
from brn_daemon.db import get_conn, init_db
from brn_daemon.timeutil import DB_TS_FMT

DAY = date(2026, 12, 7)
EMPTY = {"ids": [[]], "documents": [[]], "metadatas": [[]], "distances": [[]]}


async def _add(start: datetime, minutes: int, app: str, summary: str, category="work", state="focused") -> list[int]:
    """One activity a minute from a local time; returns the capture ids."""
    ids = []
    async with get_conn() as conn:
        for i in range(minutes):
            ts = (start + timedelta(minutes=i)).astimezone(UTC).strftime(DB_TS_FMT)
            cur = await conn.execute(
                "INSERT INTO captures (captured_at, app_name, trigger) VALUES (?, ?, 'heartbeat')", (ts, app))
            ids.append(cur.lastrowid)
            await conn.execute(
                "INSERT INTO activities (capture_id, started_at, summary, task_category, productivity_state) "
                "VALUES (?, ?, ?, ?, ?)", (cur.lastrowid, ts, summary, category, state))
        await conn.commit()
    return ids


def _service(captured: list, found=EMPTY) -> ChatService:
    embed = MagicMock()
    embed.embed_query = AsyncMock(return_value=[0.1] * 8)
    embed.aclose = AsyncMock()
    store = MagicMock()
    store.query = AsyncMock(return_value=found)
    store.query_notes = AsyncMock(return_value=EMPTY)

    async def stream(messages):
        captured.append(messages)
        yield "ok"

    return ChatService(chat_fn=AsyncMock(), stream_fn=stream, embed_client=embed, chroma_store=store)


@pytest.fixture
async def client(tmp_home):
    from brn_daemon.main import create_app

    await init_db()
    app = create_app()
    captured: list = []
    app.state.context.chat_service = _service(captured)
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as c:
        c.captured = captured
        yield c


async def test_focused_share_is_the_one_insights_reports(client):
    await _add(datetime(2026, 12, 7, 9), 20, "Code", "Wrote the parser")
    await _add(datetime(2026, 12, 7, 10), 10, "YouTube", "Watched a video", "play", "chilling")
    insights = (await client.get("/insights/summary", params={"date": DAY.isoformat()})).json()
    totals, _ = await describe_period(day_period(DAY))
    assert 0 < insights["comparison"]["productive"]["current_pct"] < 100
    assert f"Focused share: {insights['comparison']['productive']['current_pct']}%" in totals
    assert "Code 20m" in totals and "play 10m" in totals


async def test_timeline_is_in_order_with_captures_and_without_2brn(client):
    late = await _add(datetime(2026, 12, 7, 15), 5, "Slack", "Replied to the team", "communication")
    early = await _add(datetime(2026, 12, 7, 9), 5, "Code", "Wrote the parser")
    await _add(datetime(2026, 12, 7, 12), 5, "2brn", "Read the dashboard")
    _, timeline = await describe_period(day_period(DAY))
    assert [(e.title, e.text, f"{e.start:%H:%M}") for e in timeline] == [
        ("Code", "Wrote the parser", "09:00"), ("Slack", "Replied to the team", "15:00"),
    ]
    assert [e.capture_id for e in timeline] == [early[-1], late[-1]]

    totals, only_work = await describe_period(day_period(DAY), ["work"])
    assert [e.title for e in only_work] == ["Code"]
    assert "communication" in totals  # totals cover every category


async def test_a_busy_day_does_not_push_out_the_others(client):
    for i in range(MAX_TIMELINE_ENTRIES + 5):
        await _add(datetime(2026, 12, 7, 0) + timedelta(minutes=10 * i), 2, f"App{i}", f"Did {i}")
    await _add(datetime(2026, 12, 8, 9), 1, "Mail", "Sent one email")
    _, timeline = await describe_period(day_period(DAY, 2))
    assert len(timeline) <= MAX_TIMELINE_ENTRIES
    assert timeline[-1].text == "Sent one email"


async def test_part_of_a_day_covers_only_those_hours(client):
    await _add(datetime(2026, 12, 7, 9), 5, "Code", "Morning work")
    await _add(datetime(2026, 12, 7, 15), 5, "Slack", "Afternoon chat")
    period = Period(datetime(2026, 12, 7, 0), datetime(2026, 12, 7, 12))
    _, timeline = await describe_period(period)
    assert [e.text for e in timeline] == ["Morning work"]


async def test_unclassified_time_is_flagged_rather_than_read_as_unfocused(client):
    await _add(datetime(2026, 12, 7, 9), 5, "Code", "Wrote the parser")
    assert "WARNING" not in (await describe_period(day_period(DAY)))[0]
    async with get_conn() as conn:  # the model was down: captures without activities
        for i in range(5):
            ts = (datetime(2026, 12, 7, 11) + timedelta(minutes=i)).astimezone(UTC).strftime(DB_TS_FMT)
            await conn.execute(
                "INSERT INTO captures (captured_at, app_name, trigger) VALUES (?, 'Code', 'heartbeat')", (ts,))
        await conn.commit()
    assert "WARNING: 50.0% of this time was never classified" in (await describe_period(day_period(DAY)))[0]


async def test_nothing_recorded(client):
    assert await describe_period(day_period(DAY)) == ("", [])


async def test_search_hits_carry_their_capture_and_are_not_repeated(tmp_home):
    await init_db()
    ids = await _add(datetime(2026, 12, 7, 9), 5, "Code", "Wrote the parser")
    other = await _add(datetime(2026, 12, 7, 18), 1, "Notes", "Planned the week")
    noon = datetime(2026, 12, 7, 12).astimezone(UTC).strftime(DB_TS_FMT)
    captured: list = []
    service = _service(captured, {
        "ids": [[f"activity-{ids[-1]}", f"activity-{other[0]}"]],  # activity id == capture id here
        "documents": [["Wrote the parser", "Planned the week"]],
        "metadatas": [[{"timestamp": noon, "app_name": "Code"}, {"timestamp": noon, "app_name": "Notes"}]],
        "distances": [[0.1, 0.2]],
    })
    unscoped = await service.prepare("parser")
    assert [e.capture_id for e in unscoped.entries] == [ids[-1], other[0]]
    scoped = await service.prepare("parser", period=day_period(DAY))
    assert [e.capture_id for e in scoped.entries] == [ids[-1], other[0]]  # timeline first, no repeats


@pytest.mark.skipif(not hasattr(time, "tzset"), reason="needs time.tzset")
async def test_the_model_gets_local_times(tmp_home, monkeypatch):
    monkeypatch.setenv("TZ", "Asia/Kolkata")
    time.tzset()
    try:
        await init_db()
        service = _service([], {
            "ids": [["activity-1"]], "documents": [["Wrote code"]], "distances": [[0.1]],
            "metadatas": [[{"timestamp": "2026-12-07T04:54:00.000000", "app_name": "Code"}]],
        })
        prepared = await service.prepare("what did i code?")
        assert "2026-12-07 10:24" in prepared.messages[-1]["content"]
        assert "04:54" not in prepared.messages[-1]["content"]
    finally:
        monkeypatch.undo()
        time.tzset()


# ── Which period POST /chat uses ─────────────────────────────────────────────

def _searched(client) -> str | None:
    lines = client.captured[-1][-1]["content"].splitlines()
    return next((line.removeprefix("Period searched: ") for line in lines if line.startswith("Period")), None)


async def test_dates_in_the_question_beat_the_calendar(client):
    await client.post("/chat", json={"question": "what did i do on 5 March 2026?", "date_filter": "2026-12-07"})
    assert _searched(client) == "2026-03-05"


async def test_the_calendar_day_is_used_otherwise_and_no_day_means_all(client):
    await client.post("/chat", json={"question": "what did i do?", "date_filter": "2026-12-07"})
    assert _searched(client) == "2026-12-07"
    await client.post("/chat", json={"question": "what did i do?"})
    assert _searched(client) is None


async def test_a_follow_up_keeps_the_named_dates_but_not_the_calendars(client):
    cid = str(uuid4())

    async def ask(question, day):
        await client.post("/chat", json={"question": question, "date_filter": day, "conversation_id": cid})
        return _searched(client)

    assert await ask("what did i do?", "2026-12-07") == "2026-12-07"
    assert await ask("and here?", "2026-12-08") == "2026-12-08"  # the calendar moved: follow it
    assert await ask("what about 5 March 2026?", "2026-12-08") == "2026-03-05"
    assert await ask("shorter please", "2026-12-08") == "2026-03-05"
    assert await ask("shorter still", "2026-12-08") == "2026-03-05"


async def test_a_bad_calendar_day_is_rejected(client):
    assert (await client.post("/chat", json={"question": "q", "date_filter": "nope"})).status_code == 422
