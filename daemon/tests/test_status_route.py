"""/status reports the daemon's real version and whether the app started it, and
/shutdown stops it (the desktop app uses both: see ui/electron/main.ts)."""

import tomllib
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from httpx import ASGITransport, AsyncClient

from brn_daemon import main as main_mod
from brn_daemon.db import get_db_path, init_db
from brn_daemon.routes import status
from brn_daemon.timeutil import DB_TS_FMT


async def _get(path: str, method: str = "GET"):
    await init_db()
    app = main_mod.create_app()
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://t") as client:
        return await client.request(method, path)


def test_version_is_the_package_version():
    pyproject = tomllib.loads((Path(__file__).parents[1] / "pyproject.toml").read_text())
    assert status.DAEMON_VERSION == pyproject["project"]["version"]


async def test_status_reports_version_and_whether_the_app_started_it(tmp_home, monkeypatch):
    monkeypatch.setattr(status, "MANAGED_BY_APP", True)
    body = (await _get("/status")).json()
    assert body["daemon_version"] == status.DAEMON_VERSION
    assert body["managed_by_app"] is True


async def test_status_reports_how_many_captures_are_waiting(tmp_home):
    from brn_daemon.inference import InferenceQueue

    await init_db()
    app = main_mod.create_app()
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://t") as client:
        assert (await client.get("/status")).json()["unclassified_count"] == 0  # still starting
        queue = app.state.context.inference_queue = InferenceQueue(chat_fn=None, db_path_fn=None)
        await queue.enqueue(1, "Code", "w", "text")
        assert (await client.get("/status")).json()["unclassified_count"] == 1


async def test_shutdown_stops_the_daemon(tmp_home, monkeypatch):
    calls = []
    monkeypatch.setattr(status, "request_shutdown", lambda: calls.append(True))
    resp = await _get("/shutdown", method="POST")
    assert resp.status_code == 200
    assert calls == [True]


# ── Capture held back where excluded apps can't be checked (#258) ───────────


async def test_status_reports_capture_held_back_and_why(tmp_home):
    await init_db()
    app = main_mod.create_app()
    ctx = app.state.context
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://t") as client:
        body = (await client.get("/status")).json()
        assert (body["status"], body["unavailable_reason"]) == ("capturing", None)

        ctx.capture_unavailable = "wayland"
        body = (await client.get("/status")).json()
        assert (body["status"], body["unavailable_reason"]) == ("unavailable", "wayland")

        ctx.paused = True  # pausing is the user's choice, and outranks it
        body = (await client.get("/status")).json()
        assert (body["status"], body["unavailable_reason"]) == ("paused", None)


async def test_capture_loop_holds_back_when_the_window_list_cant_be_read(monkeypatch):
    from brn_daemon.capture import NO_WINDOW_LIST, CaptureUnavailable
    from brn_daemon.context import AppContext

    def unreadable():
        raise CaptureUnavailable(NO_WINDOW_LIST)

    ctx = AppContext()
    monkeypatch.setattr(main_mod, "get_windows_snapshot", unreadable)
    monkeypatch.setattr(
        main_mod, "capture_all_monitors_with_rects", lambda: pytest.fail("must not grab")
    )
    assert await main_mod._grab_or_hold(ctx) is None
    assert ctx.capture_unavailable == NO_WINDOW_LIST

    monkeypatch.setattr(main_mod, "get_windows_snapshot", lambda: ["window"])
    monkeypatch.setattr(main_mod, "capture_all_monitors_with_rects", lambda: ["monitor"])
    assert await main_mod._grab_or_hold(ctx) == (["window"], ["monitor"])
    assert ctx.capture_unavailable is None


async def test_capture_loop_holds_back_when_the_screen_cant_be_grabbed(monkeypatch):
    """Wayland: the window list may be read (GNOME's extension answers), but frames
    can't be grabbed until the user allows screen sharing, and /status says that rather
    than blaming the window list."""
    from brn_daemon.capture import CaptureUnavailable
    from brn_daemon.capture_wayland.screencast import SCREENCAST_PENDING
    from brn_daemon.context import AppContext

    def no_grab():
        raise CaptureUnavailable(SCREENCAST_PENDING)

    ctx = AppContext()
    monkeypatch.setattr(main_mod, "get_windows_snapshot", lambda: ["window"])
    monkeypatch.setattr(main_mod, "capture_all_monitors_with_rects", no_grab)
    assert await main_mod._grab_or_hold(ctx) is None
    assert ctx.capture_unavailable == SCREENCAST_PENDING


async def test_a_locked_screen_holds_capture_back_and_is_logged_once(monkeypatch, caplog):
    import mss.exception

    from brn_daemon import capture
    from brn_daemon.context import AppContext

    class Locked:
        monitors = [{}, {}]

        def __enter__(self):
            return self

        def __exit__(self, *exc):
            pass

        def grab(self, monitor):
            raise mss.exception.ScreenShotError("BitBlt")

    ctx = AppContext()
    monkeypatch.setattr(capture, "is_wayland_session", lambda: False)
    monkeypatch.setattr(capture.mss, "MSS", Locked)
    monkeypatch.setattr(main_mod, "get_windows_snapshot", lambda: [])
    for _ in range(3):
        assert await main_mod._grab_or_hold(ctx) is None
    assert ctx.capture_unavailable == "screen_unreadable"
    assert len(caplog.records) == 1


async def test_captures_today_come_from_the_database(db):
    now = datetime.now(UTC)
    for at in (now, now - timedelta(days=2)):
        await db.execute(
            "INSERT INTO captures (captured_at, trigger) VALUES (?, 'change')",
            (at.strftime(DB_TS_FMT),),
        )
    await db.commit()
    assert (await _get("/status")).json()["capture_count_today"] == 1


async def test_status_answers_when_the_database_is_damaged(tmp_home):
    app = main_mod.create_app()
    get_db_path().parent.mkdir(parents=True, exist_ok=True)
    get_db_path().write_bytes(b"not a database" * 100)
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://t") as client:
        response = await client.get("/status")
    assert (response.status_code, response.json()["capture_count_today"]) == (200, 0)
