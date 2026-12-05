"""/status reports the daemon's real version and whether the app started it, and
/shutdown stops it (the desktop app uses both: see ui/electron/main.ts)."""
import tomllib
from pathlib import Path

from httpx import ASGITransport, AsyncClient

from brn_daemon import main as main_mod
from brn_daemon.db import init_db
from brn_daemon.routes import status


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
    assert await main_mod._windows_or_hold(ctx) is None
    assert ctx.capture_unavailable == NO_WINDOW_LIST

    monkeypatch.setattr(main_mod, "get_windows_snapshot", lambda: ["window"])
    assert await main_mod._windows_or_hold(ctx) == ["window"]
    assert ctx.capture_unavailable is None
