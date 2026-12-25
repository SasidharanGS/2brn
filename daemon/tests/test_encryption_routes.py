"""The screenshot-password routes: turn encryption on, change the password, turn it off.

The promise under test: no step leaves a screenshot that nothing can decrypt.
"""

import asyncio
import os
import shutil
import threading
from pathlib import Path
from unittest.mock import AsyncMock

import aiosqlite
import keyring
import pytest
from httpx import ASGITransport, AsyncClient
from keyring.errors import KeyringError
from PIL import Image

from brn_daemon import capture_pipeline
from brn_daemon import main as main_mod
from brn_daemon.capture import save_screenshot
from brn_daemon.capture_pipeline import CaptureRecorder
from brn_daemon.capture_policy import Frame, KeptFrame
from brn_daemon.db import get_brn_home, get_conn, get_db_path, init_db
from brn_daemon.encryption import (
    decrypt_bytes,
    delete_encryption_state,
    encrypt_bytes,
    is_initialised,
    verify_password,
)
from brn_daemon.routes import settings_routes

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

    resp = await _call(
        app, "PUT", {"old_password": "password-the-first", "new_password": "password-the-second"}
    )
    assert resp.status_code == 200
    assert kr.store[("2brn", "screenshot_password")] == "password-the-second"
    # The same data key: captures keep working, and old and new screenshots decrypt.
    assert app.state.context.screenshot_key == key
    assert decrypt_bytes(shot.read_bytes(), verify_password("password-the-second")) == b"contents-a"


async def test_change_password_with_the_wrong_old_password(app, kr):
    await _enable(app)
    resp = await _call(
        app, "PUT", {"old_password": "not-the-password", "new_password": "password-the-second"}
    )
    assert resp.status_code == 401
    assert verify_password("password-the-first") is not None


async def test_change_password_is_undone_if_the_keychain_refuses_it(app, kr):
    await _enable(app)
    kr.fail_writes = True
    resp = await _call(
        app, "PUT", {"old_password": "password-the-first", "new_password": "password-the-second"}
    )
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
    resp = await _call(
        app, "PUT", {"old_password": "password-the-first", "new_password": "password-the-second"}
    )
    assert resp.status_code == 503
    assert resp.json()["detail"] == NO_SECRET_STORE_MESSAGE
    assert (get_brn_home() / "encryption.json").read_bytes() == before


# ── Turned on with encrypt_existing (what setup and Settings send) ───────────
# The daemon captures while the setup wizard runs, so screenshots can exist before
# the password is set. The promise: once it's set, no screenshot stays plaintext.


async def _saved_capture(key: bytes | None) -> Path:
    """Save a screenshot the way the capture loop does, with its captures row."""
    path = save_screenshot(Image.new("RGB", (8, 8), "white"), key=key)
    async with aiosqlite.connect(get_db_path()) as conn:
        await conn.execute(
            "INSERT INTO captures (captured_at, trigger, file_path) VALUES ('2026-12-05', 'heartbeat', ?)",
            (str(path),),
        )
        await conn.commit()
    return path


async def _capture_paths() -> list[str]:
    async with aiosqlite.connect(get_db_path()) as conn:
        cur = await conn.execute("SELECT file_path FROM captures ORDER BY id")
        return [r[0] for r in await cur.fetchall()]


async def _background_jobs_done() -> None:
    await asyncio.gather(*list(settings_routes._background_tasks))


def _plaintext_screenshots() -> list[Path]:
    return list((get_brn_home() / "screenshots").rglob("*.jpg"))


async def test_turning_on_encrypts_screenshots_saved_before_it(app, kr):
    before = await _saved_capture(key=None)

    resp = await _call(app, "POST", {"password": "password-the-first", "encrypt_existing": True})
    assert resp.status_code == 200
    await _background_jobs_done()

    key = app.state.context.screenshot_key
    after = await _saved_capture(key=key)
    assert _plaintext_screenshots() == []
    assert await _capture_paths() == [str(before) + ".enc", str(after)]
    assert after.name.endswith(".jpg.enc")
    for path in await _capture_paths():
        assert decrypt_bytes(Path(path).read_bytes(), key)[:2] == b"\xff\xd8"  # a JPEG


async def _heartbeat(recorder: CaptureRecorder, key: bytes | None, *, unchanged: bool) -> None:
    """One capture-loop tick: save, OCR and record a frame."""
    frame = Frame(
        monitor_index=1,
        image=Image.new("RGB", (8, 8), "white"),
        monitor_rect={},
        app_name="Code",
        window_title="main.py",
    )
    kept = [KeptFrame(frame=frame, trigger="heartbeat", phash="0" * 16, unchanged=unchanged)]
    loop = asyncio.get_running_loop()
    [path] = await recorder.save_kept_frames(loop, kept, key=key)
    [(text, reused)] = await recorder.ocr_kept_frames(loop, kept)
    async with get_conn() as conn:
        await recorder.record(conn, AsyncMock(), kept[0], path, text, reused)


async def test_heartbeats_keep_sharing_one_file_while_encryption_is_turned_on_changed_and_off(
    app,
    kr,
    monkeypatch,
):
    monkeypatch.setattr(capture_pipeline, "extract_text", lambda image: "text on the screen " * 3)
    ctx, recorder = app.state.context, CaptureRecorder()
    await _heartbeat(recorder, ctx.screenshot_key, unchanged=False)
    await _heartbeat(recorder, ctx.screenshot_key, unchanged=True)
    [plain] = _plaintext_screenshots()
    assert await _capture_paths() == [str(plain)] * 2

    await _call(app, "POST", {"password": "password-the-first", "encrypt_existing": True})
    await _background_jobs_done()
    await _heartbeat(recorder, ctx.screenshot_key, unchanged=True)
    [encrypted] = _encrypted_screenshots()
    assert await _capture_paths() == [str(encrypted)] * 3

    await _call(
        app, "PUT", {"old_password": "password-the-first", "new_password": "password-the-second"}
    )
    await _heartbeat(recorder, ctx.screenshot_key, unchanged=True)
    assert await _capture_paths() == [str(encrypted)] * 4

    await _call(app, "DELETE", {"password": "password-the-second"})
    await _heartbeat(recorder, ctx.screenshot_key, unchanged=True)
    assert await _capture_paths() == [str(plain)] * 5
    assert _plaintext_screenshots() == [plain] and _encrypted_screenshots() == []


async def test_a_moved_data_folder_opens_and_converts_every_screenshot(
    app, kr, tmp_path_factory, monkeypatch
):
    before = await _saved_capture(key=None)
    jpeg = before.read_bytes()
    moved = tmp_path_factory.mktemp("moved") / "data"
    shutil.copytree(get_brn_home(), moved)
    shutil.rmtree(get_brn_home() / "screenshots")
    monkeypatch.setenv("BRN_HOME", str(moved))

    async def image() -> bytes:
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://t") as client:
            resp = await client.get("/captures/1/image")
        assert resp.status_code == 200
        return resp.content

    assert await image() == jpeg

    await _call(app, "POST", {"password": "password-the-first", "encrypt_existing": True})
    await _background_jobs_done()
    [encrypted] = _encrypted_screenshots()
    assert await _capture_paths() == [str(encrypted)]
    assert await image() == jpeg


async def test_a_screenshot_being_saved_while_turning_on_is_encrypted_too(app, kr):
    ctx = app.state.context
    async with ctx.capture_lock:  # a capture tick is saving, without the key
        resp = await _call(
            app, "POST", {"password": "password-the-first", "encrypt_existing": True}
        )
        assert resp.status_code == 200
        for _ in range(5):
            await asyncio.sleep(0)
        assert settings_routes._background_tasks and not any(
            t.done() for t in settings_routes._background_tasks
        )  # it waits
        in_flight = await _saved_capture(key=None)
    await _background_jobs_done()

    assert _plaintext_screenshots() == []
    assert await _capture_paths() == [str(in_flight) + ".enc"]


# ── Turned off while screenshots are still being encrypted ───────────────────


async def _turn_off(app) -> None:
    resp = await _call(app, "DELETE", {"password": "password-the-first"})
    assert resp.status_code == 200
    assert not is_initialised()
    assert app.state.context.screenshot_key is None


def _encrypted_screenshots() -> list[Path]:
    return list((get_brn_home() / "screenshots").rglob("*.enc"))


async def test_a_screenshot_saved_while_turning_off_is_decrypted_too(app, kr, monkeypatch):
    ctx = app.state.context
    key = await _enable(app)
    before = await _saved_capture(key=key)
    loop = asyncio.get_running_loop()
    late: list[Path] = []

    async def capture_tick() -> None:
        async with ctx.capture_lock:
            late.append(await _saved_capture(key=ctx.screenshot_key))

    def decrypt_then_capture(key: bytes) -> tuple[int, int]:
        result = real_decrypt(key)
        if not late:  # the long pass has listed its files; capture saves one more
            asyncio.run_coroutine_threadsafe(capture_tick(), loop).result(timeout=5)
        return result

    real_decrypt = settings_routes.decrypt_all_screenshots
    monkeypatch.setattr(settings_routes, "decrypt_all_screenshots", decrypt_then_capture)
    await _turn_off(app)

    assert late[0].name.endswith(".jpg.enc")
    assert _encrypted_screenshots() == []
    assert await _capture_paths() == [str(p).removesuffix(".enc") for p in (before, late[0])]


async def test_turning_off_waits_for_a_capture_being_saved(app, kr):
    ctx = app.state.context
    key = await _enable(app)
    async with ctx.capture_lock:  # a capture tick is saving, with the key
        turning_off = asyncio.create_task(_turn_off(app))
        await asyncio.wait([turning_off], timeout=0.5)
        in_flight = await _saved_capture(key=key)
    await turning_off

    assert _encrypted_screenshots() == []
    assert await _capture_paths() == [str(in_flight).removesuffix(".enc")]


async def test_turning_off_waits_for_the_encrypt_existing_pass(app, kr, monkeypatch):
    before = await _saved_capture(key=None)
    turned_off = threading.Event()

    def encrypt_late(key: bytes) -> tuple[int, int]:
        turned_off.wait(timeout=0.5)  # times out when turning off waits for this pass
        return real_encrypt(key)

    real_encrypt = settings_routes.encrypt_existing_screenshots
    monkeypatch.setattr(settings_routes, "encrypt_existing_screenshots", encrypt_late)
    resp = await _call(app, "POST", {"password": "password-the-first", "encrypt_existing": True})
    assert resp.status_code == 200
    await _turn_off(app)
    turned_off.set()
    await _background_jobs_done()

    assert _encrypted_screenshots() == []
    assert await _capture_paths() == [str(before)]


async def test_turning_off_twice_never_removes_a_key_set_in_between(app, kr):
    ctx = app.state.context
    await _enable(app)
    async with ctx.bulk_encryption_lock:  # the first request to turn it off is still running
        second = asyncio.create_task(_call(app, "DELETE", {"password": "password-the-first"}))
        await asyncio.wait([second], timeout=0.5)
        delete_encryption_state()  # the first request finishes, and encryption is turned on again
        key = await _enable(app, "password-the-second")

    assert (await second).status_code == 401
    assert ctx.screenshot_key == key
    assert verify_password("password-the-second") == key
