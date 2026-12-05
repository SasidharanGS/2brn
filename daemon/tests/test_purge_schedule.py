"""The retention purge runs even when the machine is asleep at 02:00."""
from datetime import datetime, timedelta

from apscheduler.schedulers.asyncio import AsyncIOScheduler

from brn_daemon.main import PURGE_STARTUP_DELAY, schedule_purge


async def test_purge_runs_soon_after_start_up_and_a_missed_run_never_expires():
    # The daemon's own job defaults, which would otherwise drop a run missed by an hour.
    scheduler = AsyncIOScheduler(job_defaults={"misfire_grace_time": 3600, "coalesce": True})
    schedule_purge(scheduler, ctx=None)  # type: ignore[arg-type]
    scheduler.start(paused=True)
    try:
        job = scheduler.get_job("purge_daily")
        assert job is not None
        assert job.misfire_grace_time is None

        now = datetime.now().astimezone()
        assert timedelta(0) < job.next_run_time - now <= PURGE_STARTUP_DELAY

        # After that first run it's daily at 02:00 local time.
        later = job.trigger.get_next_fire_time(None, now + timedelta(hours=1))
        assert (later.hour, later.minute) == (2, 0)
    finally:
        scheduler.shutdown(wait=False)
