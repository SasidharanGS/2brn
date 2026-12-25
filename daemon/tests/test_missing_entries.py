"""The hourly job that writes journals and blog posts missed on past days."""

from datetime import UTC, date, datetime, time, timedelta
from unittest.mock import AsyncMock, MagicMock

import httpx2
import openai
import pytest

from brn_daemon import main
from brn_daemon.blog import BlogGenerator
from brn_daemon.config import BlogScheduleConfig, Config, is_blog_day, save_config
from brn_daemon.context import AppContext
from brn_daemon.journal import JournalGenerator
from brn_daemon.plugins import EventBus, EventNames
from brn_daemon.timeutil import DB_TS_FMT

TEXT = "enough readable text to be classified"


def ago(days: int) -> date:
    return date.today() - timedelta(days=days)


async def add_capture(
    db, days_ago: int, *, classified: bool = True, text: str = TEXT, failed: int = 0
):
    at = datetime.combine(ago(days_ago), time(12)).astimezone(UTC).strftime(DB_TS_FMT)
    cur = await db.execute(
        "INSERT INTO captures (captured_at, trigger, ocr_text, classify_failed) VALUES (?, 'heartbeat', ?, ?)",
        (at, text, failed),
    )
    if classified:
        await db.execute(
            "INSERT INTO activities (capture_id, started_at, summary) VALUES (?, ?, 'Wrote some code')",
            (cur.lastrowid, at),
        )
    await db.commit()


async def add_entry(db, table: str, days_ago: int, *, edited: int = 0):
    await db.execute(
        f"INSERT INTO {table} (date, content, edited_by_user) VALUES (?, 'old', ?)",
        (ago(days_ago).isoformat(), edited),
    )
    await db.commit()


async def entries(db, table: str) -> dict[str, str]:
    return dict(await (await db.execute(f"SELECT date, content FROM {table}")).fetchall())


class Job:
    """The job with a fake model."""

    def __init__(self):
        self.ctx = AppContext()
        self.chat = AsyncMock(return_value="new")

    async def run(self, times: int = 1) -> None:
        for _ in range(times):
            await main._write_missing_entry(
                self.ctx,
                JournalGenerator(chat_fn=self.chat),
                BlogGenerator(chat_fn=self.chat),
            )


@pytest.fixture
def job(db) -> Job:
    # Keep blog posts out of the way: no recent day is on this schedule.
    save_config(Config(blog_schedule=BlogScheduleConfig(frequency="monthly", day=_day_not_near())))
    return Job()


def _day_not_near() -> int:
    near = {ago(n).day for n in range(4)}
    return next(d for d in range(1, 29) if d not in near)


async def test_writes_one_entry_per_run_newest_first(db, job):
    for days_ago in (3, 1, 2):
        await add_capture(db, days_ago)
    written = []
    for _ in range(4):
        await job.run()
        written.append(sorted(await entries(db, "journals"), reverse=True))
    assert written[0] == [ago(1).isoformat()]
    assert written[1] == [ago(1).isoformat(), ago(2).isoformat()]
    assert written[2] == written[3] == [ago(n).isoformat() for n in (1, 2, 3)]
    assert job.chat.await_count == 3


async def test_leaves_today_to_its_own_time(db, job):
    await add_capture(db, 0)
    await job.run()
    job.chat.assert_not_awaited()


async def test_looks_back_30_days(db, job):
    await add_capture(db, 30)
    await add_capture(db, 31)
    await job.run(3)
    assert list(await entries(db, "journals")) == [ago(30).isoformat()]


@pytest.mark.parametrize("edited", [0, 1])
async def test_never_overwrites_an_entry(db, job, edited):
    await add_capture(db, 1)
    await add_entry(db, "journals", 1, edited=edited)
    await job.run()
    job.chat.assert_not_awaited()


async def test_leaves_a_day_that_is_being_written_from_the_app(db, job):
    await add_capture(db, 1)
    job.ctx.journal_generating.add(ago(1).isoformat())
    await job.run()
    job.chat.assert_not_awaited()


async def test_a_day_being_written_cannot_be_started_from_the_app(db, job):
    await add_capture(db, 1)

    async def chat(_messages):
        assert job.ctx.journal_generating == {ago(1).isoformat()}
        return "new"

    job.chat.side_effect = chat
    await job.run()
    assert await entries(db, "journals") == {ago(1).isoformat(): "new"}
    assert job.ctx.journal_generating == set()


async def test_waits_until_the_day_is_classified(db, job):
    await add_capture(db, 1)
    await add_capture(db, 1, classified=False)
    await add_capture(db, 2)
    await job.run(2)
    assert list(await entries(db, "journals")) == [ago(2).isoformat()]


@pytest.mark.parametrize("capture", [{"text": "sparse"}, {"text": "\n" * 40}, {"failed": 1}])
async def test_does_not_wait_for_captures_that_are_never_classified(db, job, capture):
    await add_capture(db, 1)
    await add_capture(db, 1, classified=False, **capture)
    await job.run()
    assert list(await entries(db, "journals")) == [ago(1).isoformat()]


async def test_a_day_without_activities_gets_no_entry(db, job):
    await add_capture(db, 1, classified=False, text="")
    await job.run()
    job.chat.assert_not_awaited()


async def test_writes_the_blog_post_after_the_journal_it_is_based_on(db, job):
    save_config(Config())  # a post every day
    await add_capture(db, 1)
    await job.run()
    assert await entries(db, "blog_posts") == {}
    await job.run()
    assert list(await entries(db, "blog_posts")) == [ago(1).isoformat()]
    assert "## Journal Entry\nnew" in job.chat.await_args.args[0][1]["content"]


async def test_writes_blog_posts_only_on_their_days(db, job):
    save_config(
        Config(
            blog_schedule=BlogScheduleConfig(
                frequency="weekly", days_of_week=[ago(2).strftime("%a").lower()]
            )
        )
    )
    for days_ago in (1, 2, 3):
        await add_capture(db, days_ago)
    await job.run(5)
    assert list(await entries(db, "blog_posts")) == [ago(2).isoformat()]


@pytest.mark.parametrize(
    "schedule, days",
    [
        (BlogScheduleConfig(), [1, 2, 3, 4, 5, 6, 7, 8]),
        (BlogScheduleConfig(frequency="weekly", days_of_week=["mon", "sun"]), [1, 7, 8]),
        (BlogScheduleConfig(frequency="weekly"), [1, 2, 3, 4, 5, 6, 7, 8]),  # as blog_cron_kwargs
        (BlogScheduleConfig(frequency="monthly", day=5), [5]),
    ],
)
def test_is_blog_day(schedule, days):
    assert [
        d for d in range(1, 9) if is_blog_day(schedule, date(2026, 6, d))
    ] == days  # 1 June is a Monday


async def test_sends_no_event_for_an_old_entry(db, job):
    save_config(Config())
    await add_capture(db, 1)
    job.ctx.event_bus = bus = EventBus()
    received = AsyncMock()
    for name in EventNames.ALL:
        bus.subscribe(name, received)
    await job.run(2)
    assert len(await entries(db, "blog_posts")) == 1
    received.assert_not_awaited()


async def test_stops_when_the_provider_is_down_and_tries_again_next_time(db, job):
    await add_capture(db, 1)
    await add_capture(db, 2)
    job.chat.side_effect = ConnectionError
    await job.run()
    assert job.chat.await_count == 1
    job.chat.side_effect = None
    await job.run()
    assert list(await entries(db, "journals")) == [ago(1).isoformat()]


async def test_a_day_the_provider_refuses_does_not_block_older_ones(db, job):
    await add_capture(db, 1)
    await add_capture(db, 2)
    refusal = openai.BadRequestError(
        "no", response=httpx2.Response(400, request=httpx2.Request("POST", "http://x")), body=None
    )
    job.chat.side_effect = [refusal, "new"]
    await job.run()
    assert list(await entries(db, "journals")) == [ago(2).isoformat()]


async def test_the_daemon_runs_it_soon_after_start_up_and_then_hourly(tmp_home, monkeypatch):
    for name in ("SearchModel", "start_wayland_capture", "stop_wayland_capture"):
        monkeypatch.setattr(main, name, MagicMock())
    monkeypatch.setattr(main, "_capture_loop", AsyncMock())
    app = main.create_app()
    async with main.lifespan(app):
        scheduler = app.state.context.scheduler
        assert scheduler.get_job("journal_job") and scheduler.get_job("blog_job")
        job = scheduler.get_job("missing_entries")
        now = datetime.now().astimezone()
        assert timedelta(0) < job.next_run_time - now <= main.STARTUP_DELAY
        first = job.trigger.get_next_fire_time(None, now)
        second = job.trigger.get_next_fire_time(first, first + timedelta(seconds=1))
        assert second - first == timedelta(hours=1)


async def test_only_a_new_install_starts_with_the_shorter_screenshot_period(tmp_home, monkeypatch):
    for name in ("SearchModel", "start_wayland_capture", "stop_wayland_capture"):
        monkeypatch.setattr(main, name, MagicMock())
    monkeypatch.setattr(main, "_capture_loop", AsyncMock())
    async with main.lifespan(main.create_app()):
        assert main.load_config().screenshot_months == 3
    (tmp_home / "config.json").write_text('{"purge_months": 6}')
    async with main.lifespan(main.create_app()):
        assert main.load_config().screenshot_months == 6
