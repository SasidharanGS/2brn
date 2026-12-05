"""The screenshot-password routes: turn encryption on, change the password, turn it off.

The promise under test: no step leaves a screenshot that nothing can decrypt.
"""
import os
from pathlib import Path

import keyring
import pytest
from httpx import ASGITransport, AsyncClient
from keyring.errors import KeyringError

from brn_daemon import main as main_mod
from brn_daemon.db import get_brn_home, init_db
from brn_daemon.encryption import (
    decrypt_bytes,
    encrypt_bytes,
    is_initialised,
    verify_password,
)

URL = "/settings/screenshot-password"


class FakeKeyring:
    def __init__(self):
        self.store: dict[tuple[str, str], str] = {}
        self.fail_writes = False

    def get_password(self, service, name):
        return self.store.get((service, name))

    def set_password(self, service, name, value):
        if self.fail_writes:
            raise KeyringError("keychain locked")
        self.store[(service, name)] = value

    def delete_password(self, service, name):
        self.store.pop((service, name), None)


@pytest.fixture
def kr(monkeypatch):
    fake = FakeKeyring()
    for name in ("get_password", "set_password", "delete_password"):
        monkeypatch.setattr(keyring, name, getattr(fake, name))
    monkeypatch.delenv("BRN_SCREENSHOT_PASSWORD", raising=False)
    return fake


@pytest.fixture
async def app(tmp_home, kr):
    await init_db()
    return main_mod.create_app()


async def _call(app, method, json):
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://t") as client:
        return await client.request(method, URL, json=json)


def _screenshot(name: str, body: bytes, key: bytes) -> Path:
    d = get_brn_home() / "screenshots" / "2026" / "05" / "23"
    d.mkdir(parents=True, exist_ok=True)
    path = d / f"{name}.jpg.enc"
    path.write_bytes(encrypt_bytes(body, key))
    return path


async def _enable(app, password="password-the-first") -> bytes:
    resp = await _call(app, "POST", {"password": password, "encrypt_existing": False})
    assert resp.status_code == 200
    key = app.state.context.screenshot_key
    assert key is not None
    return key


async def test_enable_stores_the_password_and_loads_the_key(app, kr):
    key = await _enable(app)
    assert is_initialised()
    assert kr.store[("2brn", "screenshot_password")] == "password-the-first"
    assert verify_password("password-the-first") == key


async def test_enable_is_undone_if_the_keychain_refuses_the_password(app, kr):
    kr.fail_writes = True
    resp = await _call(app, "POST", {"password": "password-the-first", "encrypt_existing": False})
    assert resp.status_code == 500
    assert not is_initialised()
    assert app.state.context.screenshot_key is None


async def test_change_password_keeps_every_screenshot_readable(app, kr):
    key = await _enable(app)
    shot = _screenshot("a", b"contents-a", key)

    resp = await _call(app, "PUT", {"old_password": "password-the-first", "new_password": "password-the-second"})
    assert resp.status_code == 200
    assert kr.store[("2brn", "screenshot_password")] == "password-the-second"
    # The same data key: captures keep working, and old and new screenshots decrypt.
    assert app.state.context.screenshot_key == key
    assert decrypt_bytes(shot.read_bytes(), verify_password("password-the-second")) == b"contents-a"


async def test_change_password_with_the_wrong_old_password(app, kr):
    await _enable(app)
    resp = await _call(app, "PUT", {"old_password": "not-the-password", "new_password": "password-the-second"})
    assert resp.status_code == 401
    assert verify_password("password-the-first") is not None


async def test_change_password_is_undone_if_the_keychain_refuses_it(app, kr):
    await _enable(app)
    kr.fail_writes = True
    resp = await _call(app, "PUT", {"old_password": "password-the-first", "new_password": "password-the-second"})
    assert resp.status_code == 500
    # encryption.json still matches the password in the keychain.
    assert verify_password(kr.store[("2brn", "screenshot_password")]) is not None


async def test_disable_decrypts_and_removes_the_key(app, kr):
    key = await _enable(app)
    shot = _screenshot("a", b"contents-a", key)

    resp = await _call(app, "DELETE", {"password": "password-the-first"})
    assert resp.status_code == 200
    assert shot.with_suffix("").read_bytes() == b"contents-a"
    assert not is_initialised()
    assert ("2brn", "screenshot_password") not in kr.store


async def test_disable_keeps_the_key_while_any_screenshot_is_still_encrypted(app, kr):
    key = await _enable(app)
    good = _screenshot("a", b"contents-a", key)
    bad = _screenshot("b", b"contents-b", os.urandom(32))  # damaged / under another key

    resp = await _call(app, "DELETE", {"password": "password-the-first"})
    assert resp.status_code == 500
    assert "1 screenshot" in resp.json()["detail"]
    assert good.with_suffix("").read_bytes() == b"contents-a"
    assert bad.exists()
    # Encryption stays on, with its key, so nothing becomes unreadable.
    assert is_initialised()
    assert kr.store[("2brn", "screenshot_password")] == "password-the-first"
    assert app.state.context.screenshot_key == key


@pytest.fixture
def no_secret_store():
    """A desktop with no secret store: keyring falls back to its fail backend."""
    from keyring.backends import fail
    keyring.set_keyring(fail.Keyring())  # the autouse memory_keyring fixture restores it


async def test_enable_without_a_secret_store_says_why_and_writes_nothing(app, kr, no_secret_store):
    from brn_daemon.config import NO_SECRET_STORE_MESSAGE
    resp = await _call(app, "POST", {"password": "password-the-first", "encrypt_existing": False})
    assert resp.status_code == 503
    assert resp.json()["detail"] == NO_SECRET_STORE_MESSAGE
    assert not (get_brn_home() / "encryption.json").exists()
    assert kr.store == {}
    assert app.state.context.screenshot_key is None


async def test_change_password_without_a_secret_store_says_why(app, kr):
    from keyring.backends import fail

    from brn_daemon.config import NO_SECRET_STORE_MESSAGE
    await _enable(app)  # set up while a secret store was still there
    keyring.set_keyring(fail.Keyring())  # the autouse memory_keyring fixture restores it
    before = (get_brn_home() / "encryption.json").read_bytes()
    resp = await _call(app, "PUT", {"old_password": "password-the-first", "new_password": "password-the-second"})
    assert resp.status_code == 503
    assert resp.json()["detail"] == NO_SECRET_STORE_MESSAGE
    assert (get_brn_home() / "encryption.json").read_bytes() == before
