"""Screenshot encryption fails closed: on, with no key loaded, nothing is captured
until the password is entered (never plaintext screenshots)."""

import keyring
import pytest
from httpx import ASGITransport, AsyncClient

from brn_daemon import main as main_mod
from brn_daemon.db import init_db
from brn_daemon.encryption import initialize_encryption, is_locked


@pytest.fixture
def kr(monkeypatch):
    store: dict[tuple[str, str], str] = {}
    monkeypatch.setattr(keyring, "get_password", lambda s, n: store.get((s, n)))
    monkeypatch.setattr(keyring, "set_password", lambda s, n, v: store.__setitem__((s, n), v))
    monkeypatch.delenv("BRN_SCREENSHOT_PASSWORD", raising=False)
    return store


@pytest.fixture
async def locked_app(tmp_home, kr):
    """Encryption is on, but this daemon started without the key (no keychain entry)."""
    await init_db()
    initialize_encryption("password-the-first")
    app = main_mod.create_app()
    assert app.state.context.screenshot_key is None
    return app


async def _client(app):
    return AsyncClient(transport=ASGITransport(app=app), base_url="http://t")


def test_locked_only_when_encryption_is_on_and_no_key_is_loaded(tmp_home):
    assert not is_locked(None)  # encryption off
    key = initialize_encryption("password-the-first")
    assert is_locked(None)
    assert not is_locked(key)


async def test_status_and_settings_say_capture_is_locked(locked_app):
    async with await _client(locked_app) as client:
        assert (await client.get("/status")).json()["status"] == "locked"
        assert (await client.get("/settings")).json()["screenshot_encryption_locked"] is True


async def test_unlock_needs_the_right_password(locked_app):
    async with await _client(locked_app) as client:
        resp = await client.post(
            "/settings/screenshot-password/unlock", json={"password": "not-the-password"}
        )
    assert resp.status_code == 401
    assert locked_app.state.context.screenshot_key is None


async def test_unlock_resumes_capture_and_saves_the_password(locked_app, kr):
    async with await _client(locked_app) as client:
        resp = await client.post(
            "/settings/screenshot-password/unlock", json={"password": "password-the-first"}
        )
        assert resp.status_code == 200
        assert (await client.get("/status")).json()["status"] == "capturing"
    assert locked_app.state.context.screenshot_key is not None
    assert kr[("2brn", "screenshot_password")] == "password-the-first"
