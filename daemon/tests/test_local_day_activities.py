"""The Timeline, the calendar dots and plugin payloads use the user's local day, like
journals do, not the UTC day. Run under Asia/Kolkata (UTC+5:30), where activity between
00:00 and 05:30 local used to land on the previous day."""

import os
import sys
import time
from datetime import UTC, datetime

import aiosqlite
import pytest
from httpx import ASGITransport, AsyncClient

from brn_daemon import main as main_mod
from brn_daemon.db import get_db_path, init_db

pytestmark = pytest.mark.skipif(sys.platform == "win32", reason="time.tzset() is Unix-only")


@pytest.fixture
def kolkata():
    prev = os.environ.get("TZ")
    os.environ["TZ"] = "Asia/Kolkata"
    time.tzset()
    yield
    if prev is None:
        os.environ.pop("TZ", None)
    else:
        os.environ["TZ"] = prev
    time.tzset()


async def _client_with(started_at: list[str]):
    await init_db()
    async with aiosqlite.connect(get_db_path()) as conn:
        for i, ts in enumerate(started_at, start=1):
            await conn.execute(
                "INSERT INTO activities (id, started_at, summary, tags, task_category, "
                "task_category_confidence, productivity_state, productivity_confidence, "
                "category_overridden_by_user) VALUES (?, ?, 's', '[]', 'work', 0.9, 'focused', 0.9, 0)",
                (i, ts),
            )
            await conn.execute("INSERT INTO captures (id, captured_at) VALUES (?, ?)", (i, ts))
        await conn.commit()
    return AsyncClient(transport=ASGITransport(app=main_mod.create_app()), base_url="http://t")


async def test_timeline_day_is_the_local_day(tmp_home, kolkata):
    async with await _client_with(
        [
            "2026-06-07T20:00:00.000000",  # 8 June 01:30 local
            "2026-06-08T17:00:00.000000",  # 8 June 22:30 local
            "2026-06-08T19:00:00.000000",  # 9 June 00:30 local
        ]
    ) as client:
        day = (await client.get("/activities?date=2026-06-08")).json()
    assert [a["id"] for a in day] == [1, 2]


async def test_calendar_dots_are_local_days_including_across_a_month_start(tmp_home, kolkata):
    async with await _client_with(
        [
            "2026-05-31T20:00:00.000000",  # 1 June 01:30 local: a June dot, not May
            "2026-06-15T10:00:00.000000",  # 15 June
            "2026-06-30T19:00:00.000000",  # 1 July 00:30 local: not June
        ]
    ) as client:
        june = (await client.get("/activities/dates?month=2026-06")).json()
        may = (await client.get("/activities/dates?month=2026-05")).json()
    assert june == ["2026-06-01", "2026-06-15"]
    assert may == []


async def test_timeline_rejects_a_malformed_date(tmp_home):
    async with await _client_with([]) as client:
        assert (await client.get("/activities?date=June")).status_code == 400
        assert (await client.get("/activities/dates?month=2026-13")).status_code == 400


async def test_plugin_payloads_carry_the_local_date(tmp_home, kolkata, monkeypatch):
    from brn_daemon.plugins import orchestrator as orch_mod

    class Fixed(datetime):
        @classmethod
        def now(cls, tz=None):
            utc = datetime(2026, 6, 7, 20, 0, tzinfo=UTC)  # 8 June 01:30 local
            return utc if tz else utc.astimezone().replace(tzinfo=None)

    monkeypatch.setattr(orch_mod, "datetime", Fixed)
    orchestrator = orch_mod.PluginOrchestrator.__new__(orch_mod.PluginOrchestrator)
    payloads = []

    async def load_rule(rule_id):
        return {"id": rule_id}

    async def execute(rule, payload):
        payloads.append(payload)

    monkeypatch.setattr(orchestrator, "_load_rule", load_rule, raising=False)
    monkeypatch.setattr(orchestrator, "_execute", execute, raising=False)
    await orchestrator._run_scheduled(1)
    assert payloads[0]["date"] == "2026-06-08"
    assert payloads[0]["time"] == "01:30:00"
