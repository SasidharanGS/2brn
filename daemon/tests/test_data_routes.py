"""Export my data / delete all my data (#193)."""

import io
import json
import zipfile

import aiosqlite
import pytest
from httpx import ASGITransport, AsyncClient
from keyring.errors import KeyringError, PasswordDeleteError
from PIL import Image

from brn_daemon import config, user_data
from brn_daemon import main as main_mod
from brn_daemon.db import get_brn_home, get_db_path, init_db
from brn_daemon.encryption import encrypt_bytes
from brn_daemon.repository import create_device
from brn_daemon.routes import data_routes
from brn_daemon.user_data import (
    WIPE_MARKER,
    finish_pending_wipe,
    is_safe_to_wipe,
    mark_wipe_pending,
    wipe_brn_home,
)

_AUTH = {"Authorization": "Bearer secret-token"}


class FakeKeyring:
    """In-memory stand-in for the ``keyring`` module (only what delete-all uses)."""

    def __init__(self, entries):
        self.store = set(entries)

    def delete_password(self, service, name):
        if (service, name) not in self.store:
            raise PasswordDeleteError("not found")
        self.store.remove((service, name))


@pytest.fixture
def fake_keyring(monkeypatch):
    kr = FakeKeyring(
        {
            ("2brn", "chat_api_key"),
            ("2brn", "embed_api_key"),
            ("2brn", "screenshot_password"),
            ("2brn", "gateway_token"),
            ("2brn-plugins", "plugin.github.GITHUB_TOKEN"),
            ("2brn", "plugin.github.GITHUB_TOKEN"),  # legacy, pre-migration location
            ("unrelated-app", "secret"),
        }
    )
    monkeypatch.setattr(config, "keyring", kr)
    return kr


@pytest.fixture
def shutdown_calls(monkeypatch):
    calls = []
    monkeypatch.setattr(data_routes, "request_shutdown", lambda: calls.append(True))
    return calls


async def _client(app, client=("127.0.0.1", 1234)):
    return AsyncClient(transport=ASGITransport(app=app, client=client), base_url="http://t")


async def _app():
    await init_db()
    app = main_mod.create_app()
    app.state.context.api_token = "secret-token"
    return app


def _jpeg_bytes() -> bytes:
    buf = io.BytesIO()
    Image.new("RGB", (4, 4), "red").save(buf, "JPEG")
    return buf.getvalue()


async def _seed(tmp_home):
    async with aiosqlite.connect(get_db_path()) as conn:
        await conn.execute(
            "INSERT INTO journals (date, content, generated_at) VALUES ('2026-11-01', '# Monday', 'x')"
        )
        await conn.execute(
            "INSERT INTO blog_posts (date, content, generated_at) VALUES ('2026-11-01', 'Post body', 'x')"
        )
        cur = await conn.execute(
            "INSERT INTO captures (captured_at, app_name, window_title) "
            "VALUES ('2026-11-01T09:00:00', 'Code', 'main.py')"
        )
        await conn.execute(
            "INSERT INTO activities (capture_id, started_at, summary, task_category) "
            "VALUES (?, '2026-11-01T09:00:00', 'Writing tests', 'work')",
            (cur.lastrowid,),
        )
        await conn.execute(
            "INSERT INTO plugins (name, command, env_keys) VALUES ('github', 'npx', '[\"GITHUB_TOKEN\"]')"
        )
        await conn.commit()
    day = tmp_home / "screenshots" / "2026" / "11" / "01"
    day.mkdir(parents=True)
    (day / "090000_m1.jpg").write_bytes(_jpeg_bytes())
    key = b"k" * 32
    (day / "090100_m1.jpg.enc").write_bytes(encrypt_bytes(_jpeg_bytes(), key))
    return key


async def test_export_contains_readable_journals_blog_and_activities(tmp_home):
    app = await _app()
    await _seed(tmp_home)
    async with await _client(app) as client:
        resp = await client.get("/data/export", headers=_AUTH)
    assert resp.status_code == 200
    assert resp.headers["content-type"] == "application/zip"
    zf = zipfile.ZipFile(io.BytesIO(resp.content))
    names = set(zf.namelist())
    assert {
        "README.txt",
        "journals/2026-11-01.md",
        "blog/2026-11-01.md",
        "activities.json",
    } <= names
    assert not any(n.startswith("screenshots/") for n in names), "screenshots are opt-in"
    assert zf.read("journals/2026-11-01.md").decode() == "# Monday"
    assert zf.read("blog/2026-11-01.md").decode() == "Post body"
    [activity] = json.loads(zf.read("activities.json"))
    assert activity["summary"] == "Writing tests"
    assert activity["app_name"] == "Code"
    assert activity["window_title"] == "main.py"


async def test_export_with_screenshots_decrypts_encrypted_files(tmp_home):
    app = await _app()
    key = await _seed(tmp_home)
    app.state.context.screenshot_key = key
    async with await _client(app) as client:
        resp = await client.get("/data/export?screenshots=true", headers=_AUTH)
    zf = zipfile.ZipFile(io.BytesIO(resp.content))
    assert zf.read("screenshots/2026/11/01/090000_m1.jpg") == _jpeg_bytes()
    # The encrypted capture comes out as a plain JPEG anyone can open.
    assert zf.read("screenshots/2026/11/01/090100_m1.jpg") == _jpeg_bytes()
    assert not any(n.endswith(".enc") for n in zf.namelist())


async def test_export_skips_encrypted_screenshots_without_a_key(tmp_home):
    app = await _app()
    await _seed(tmp_home)
    async with await _client(app) as client:
        resp = await client.get("/data/export?screenshots=true", headers=_AUTH)
    names = zipfile.ZipFile(io.BytesIO(resp.content)).namelist()
    assert "screenshots/2026/11/01/090000_m1.jpg" in names
    assert not any("090100" in n for n in names)


async def test_storage_is_split_by_what_uses_it(tmp_home):
    app = await _app()
    async with await _client(app) as client:
        before = (await client.get("/data/storage", headers=_AUTH)).json()
        shot = get_brn_home() / "screenshots" / "2026" / "12" / "25" / "a.jpg"
        shot.parent.mkdir(parents=True)
        shot.write_bytes(b"x" * 500)
        (get_brn_home() / "2brn.db.bak").write_bytes(b"x" * 70)
        after = (await client.get("/data/storage", headers=_AUTH)).json()
    assert before["database"] > 0
    assert (after["screenshots"], after["other"] - before["other"]) == (500, 70)


async def test_data_endpoints_are_desktop_only(tmp_home, fake_keyring, shutdown_calls):
    """A paired phone (device token over the LAN) can neither export nor delete."""
    app = await _app()
    _, device_token = await create_device("Pixel")
    headers = {"Authorization": f"Bearer {device_token}"}
    async with await _client(app, client=("192.168.1.50", 5555)) as client:
        assert (await client.get("/data/export", headers=headers)).status_code == 403
        assert (await client.get("/data/storage", headers=headers)).status_code == 403
        resp = await client.post("/data/delete-all", json={"confirm": "DELETE"}, headers=headers)
        assert resp.status_code == 403
    assert not shutdown_calls
    assert len(fake_keyring.store) == 7


@pytest.mark.parametrize("body", [{}, {"confirm": ""}, {"confirm": "delete"}, {"confirm": "yes"}])
async def test_delete_all_requires_typed_confirmation(tmp_home, fake_keyring, shutdown_calls, body):
    app = await _app()
    async with await _client(app) as client:
        resp = await client.post("/data/delete-all", json=body, headers=_AUTH)
    assert resp.status_code in (400, 422)
    assert not shutdown_calls
    assert not app.state.context.wipe_on_shutdown
    assert len(fake_keyring.store) == 7


async def test_delete_all_removes_keychain_entries_and_schedules_wipe(
    tmp_home, fake_keyring, shutdown_calls
):
    app = await _app()
    await _seed(tmp_home)
    async with await _client(app) as client:
        resp = await client.post("/data/delete-all", json={"confirm": "DELETE"}, headers=_AUTH)
    assert resp.status_code == 200
    # Every 2brn entry is gone; other apps' entries are untouched.
    assert fake_keyring.store == {("unrelated-app", "secret")}
    ctx = app.state.context
    assert ctx.paused is True
    assert ctx.wipe_on_shutdown is True
    assert shutdown_calls == [True]
    # Recorded on disk too, so an interrupted shutdown still ends in a wipe.
    assert (tmp_home / WIPE_MARKER).is_file()


async def test_an_interrupted_wipe_is_finished_at_the_next_start(tmp_home):
    await init_db()
    await _seed(tmp_home)
    mark_wipe_pending()  # delete-all was confirmed, then the daemon stopped before wiping

    assert finish_pending_wipe() is True
    assert not tmp_home.exists()


async def test_a_wipe_that_fails_part_way_keeps_its_marker(tmp_home, monkeypatch):
    await init_db()
    mark_wipe_pending()

    def fail(path, *args, **kwargs):
        raise OSError("busy")

    monkeypatch.setattr(user_data.shutil, "rmtree", fail)
    with pytest.raises(OSError):
        wipe_brn_home()
    assert (tmp_home / WIPE_MARKER).is_file(), "the next start must retry the wipe"


async def test_nothing_is_wiped_without_the_marker(tmp_home):
    await init_db()
    assert finish_pending_wipe() is False
    assert (tmp_home / "2brn.db").is_file()


async def test_delete_all_stops_if_keychain_removal_fails(tmp_home, monkeypatch, shutdown_calls):
    class LockedKeyring:
        def delete_password(self, service, name):
            raise KeyringError("keychain locked")

    monkeypatch.setattr(config, "keyring", LockedKeyring())
    app = await _app()
    async with await _client(app) as client:
        resp = await client.post("/data/delete-all", json={"confirm": "DELETE"}, headers=_AUTH)
    assert resp.status_code == 500
    assert not app.state.context.wipe_on_shutdown
    assert not shutdown_calls


async def test_delete_all_refuses_when_brn_home_is_the_home_folder(
    tmp_path,
    monkeypatch,
    fake_keyring,
    shutdown_calls,
):
    monkeypatch.setenv("BRN_HOME", str(tmp_path))
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("USERPROFILE", str(tmp_path))  # Path.home() on Windows
    app = await _app()
    async with await _client(app) as client:
        resp = await client.post("/data/delete-all", json={"confirm": "DELETE"}, headers=_AUTH)
    assert resp.status_code == 409
    assert not shutdown_calls
    assert len(fake_keyring.store) == 7


def test_is_safe_to_wipe(tmp_path, monkeypatch):
    monkeypatch.setenv("HOME", str(tmp_path / "me"))
    monkeypatch.setenv("USERPROFILE", str(tmp_path / "me"))  # Path.home() on Windows
    brn_home = tmp_path / "me" / ".2brn"
    brn_home.mkdir(parents=True)
    (brn_home / "2brn.db").write_text("")
    assert is_safe_to_wipe(brn_home)
    assert not is_safe_to_wipe(tmp_path / "me")
    assert not is_safe_to_wipe(tmp_path)


def test_is_safe_to_wipe_refuses_a_folder_without_a_2brn_database(tmp_path, monkeypatch):
    # e.g. BRN_HOME pointed at ~/Documents by mistake: never delete it.
    monkeypatch.setenv("HOME", str(tmp_path / "me"))
    monkeypatch.setenv("USERPROFILE", str(tmp_path / "me"))  # Path.home() on Windows
    documents = tmp_path / "me" / "Documents"
    documents.mkdir(parents=True)
    (documents / "thesis.docx").write_text("precious")
    assert not is_safe_to_wipe(documents)


async def test_wipe_then_restart_is_a_fresh_first_run(tmp_home):
    await init_db()
    await _seed(tmp_home)
    (tmp_home / "config.json").write_text("{}")
    (tmp_home / "api_token").write_text("old")
    (tmp_home / "2brn.db.bak").write_text("backup from an upgrade")

    wipe_brn_home()
    assert not tmp_home.exists()

    await init_db()  # what the restarted daemon does on startup
    async with aiosqlite.connect(get_db_path()) as conn:
        for table in ("journals", "blog_posts", "activities", "captures", "plugins"):
            cur = await conn.execute(f"SELECT COUNT(*) FROM {table}")
            assert (await cur.fetchone())[0] == 0, table
    assert not (tmp_home / "2brn.db.bak").exists()
    assert sorted(p.name for p in tmp_home.iterdir() if not p.name.startswith("2brn.db")) == [
        "screenshots"
    ]


def test_delete_all_keychain_entries_tolerates_missing_entries(monkeypatch):
    kr = FakeKeyring({("2brn", "chat_api_key")})
    monkeypatch.setattr(config, "keyring", kr)
    config.delete_all_keychain_entries([("notion", "NOTION_KEY")])
    assert kr.store == set()
