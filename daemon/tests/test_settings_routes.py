"""Tests that PUT /settings with provider fields rebuilds in-memory AI clients."""
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from httpx import ASGITransport, AsyncClient


@pytest.fixture
async def test_client(tmp_home):
    """Minimal FastAPI test client; yields ``(client, ctx)`` with context stubs."""
    from brn_daemon.blog import BlogGenerator
    from brn_daemon.chat import ChatService
    from brn_daemon.journal import JournalGenerator
    from brn_daemon.main import create_app

    fake_chat_fn = AsyncMock(return_value='{"summary":"x","tags":[],"task_category":"work","task_category_confidence":0.9,"productivity_state":"productive","productivity_confidence":0.9}')
    fake_stream_fn = AsyncMock()
    fake_embed_client = MagicMock()
    fake_embed_client.aclose = AsyncMock()
    fake_chroma = MagicMock()
    fake_chroma.query = MagicMock(return_value={"ids": [[]], "documents": [[]], "metadatas": [[]]})
    fake_chroma.query_notes = MagicMock(return_value={"ids": [[]], "documents": [[]], "metadatas": [[]]})

    app = create_app()
    ctx = app.state.context
    ctx.chat_service = ChatService(
        chat_fn=fake_chat_fn,
        stream_fn=fake_stream_fn,
        embed_client=fake_embed_client,
        chroma_store=fake_chroma,
    )
    ctx.embed_client = fake_embed_client
    ctx.inference_queue = MagicMock()
    ctx.inference_queue.retry_rejected = AsyncMock()
    ctx.inference_queue._chat_fn = fake_chat_fn
    ctx.inference_queue._embedding_service = MagicMock()
    ctx.journal_generator = JournalGenerator(chat_fn=fake_chat_fn)
    ctx.blog_generator = BlogGenerator(chat_fn=fake_chat_fn)
    ctx.plugin_orchestrator = MagicMock()
    ctx.plugin_orchestrator.chat_fn = fake_chat_fn
    ctx.chroma_store = fake_chroma

    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        yield client, ctx


async def test_put_settings_with_provider_rebuilds_clients(test_client, tmp_home):
    """PUT /settings with chat_provider must rebuild in-memory AI clients."""
    client, ctx = test_client
    original_chat_service = ctx.chat_service

    new_chat_fn = AsyncMock(return_value="new")

    with patch("brn_daemon.services.make_chat_fn", return_value=(new_chat_fn, AsyncMock())) as mock_chat:
        resp = await client.put("/settings", json={
            "chat_provider": {"type": "openai", "base_url": "http://new", "model": "gpt-4o"}
        })

    assert resp.status_code == 200
    mock_chat.assert_called_once()
    # ChatService must have been replaced with a new instance
    assert ctx.chat_service is not original_chat_service
    # Captures the old provider rejected get another chance
    ctx.inference_queue.retry_rejected.assert_awaited_once()
    # ...that still searches with the built-in model
    assert ctx.chat_service._embed_client is ctx.embed_client


async def test_put_settings_without_provider_skips_rebuild(test_client, tmp_home):
    """PUT /settings with no provider fields must NOT rebuild AI clients."""
    client, ctx = test_client
    original = ctx.chat_service

    with patch("brn_daemon.services.make_chat_fn") as mock_chat:
        resp = await client.put("/settings", json={"capture_interval_seconds": 30})

    assert resp.status_code == 200
    mock_chat.assert_not_called()
    assert ctx.chat_service is original


async def test_settings_lan_access_roundtrip(test_client, tmp_home):
    """GET /settings returns lan_access; PUT /settings updates it."""
    client, _ = test_client
    r_get = await client.get("/settings")
    assert "lan_access" in r_get.json()
    original = r_get.json()["lan_access"]

    r_put = await client.put("/settings", json={"lan_access": not original})
    assert r_put.status_code == 200

    r_get2 = await client.get("/settings")
    assert r_get2.json()["lan_access"] == (not original)


# ── capture-loop tuning (issue #52) ─────────────────────────────────────────


async def test_capture_tuning_roundtrip(test_client, tmp_home):
    client, _ = test_client
    resp = await client.put("/settings", json={
        "capture_interval_seconds": 90,
        "change_cooldown_seconds": 10,
        "max_idle_tick_seconds": 30,
        "similarity_threshold": 0.9,
    })
    assert resp.status_code == 200
    got = (await client.get("/settings")).json()
    assert got["capture_interval_seconds"] == 90
    assert got["change_cooldown_seconds"] == 10.0
    assert got["max_idle_tick_seconds"] == 30.0
    assert got["similarity_threshold"] == 0.9


async def test_put_settings_rejects_out_of_range_threshold(test_client, tmp_home):
    client, _ = test_client
    resp = await client.put("/settings", json={"similarity_threshold": 0.4})
    assert resp.status_code == 422


async def test_put_settings_rejects_idle_tick_at_or_above_heartbeat(test_client, tmp_home):
    client, _ = test_client
    resp = await client.put(
        "/settings", json={"capture_interval_seconds": 30, "max_idle_tick_seconds": 30}
    )
    assert resp.status_code == 400
    assert "max_idle_tick_seconds" in resp.json()["detail"]


# ── Excluded apps: seen-app suggestions + case-insensitive names (issue #296) ──


async def _seed_captures(*app_names):
    import aiosqlite

    from brn_daemon.db import get_db_path, init_db

    await init_db()
    async with aiosqlite.connect(get_db_path()) as conn:
        await conn.executemany(
            "INSERT INTO captures (captured_at, app_name) VALUES ('2026-12-01T10:00:00', ?)",
            [(name,) for name in app_names],
        )
        await conn.commit()


async def test_seen_apps_lists_distinct_captured_app_names(test_client, tmp_home):
    client, _ = test_client
    await _seed_captures("VSCodium", "Safari", "VSCodium", "", None, "alacritty")

    resp = await client.get("/settings/seen-apps")

    assert resp.status_code == 200
    assert resp.json() == ["alacritty", "Safari", "VSCodium"]


async def test_add_exclusion_rejects_a_name_differing_only_in_case(test_client, tmp_home):
    client, ctx = test_client
    await _seed_captures()
    assert (await client.post("/settings/exclusions", json={"app_name": "VSCodium"})).status_code == 200

    resp = await client.post("/settings/exclusions", json={"app_name": "vscodium"})

    assert resp.status_code == 409


async def test_add_exclusion_saves_a_never_seen_name(test_client, tmp_home):
    """An app not opened yet can still be excluded; the UI only warns."""
    client, _ = test_client
    await _seed_captures("Safari")

    resp = await client.post("/settings/exclusions", json={"app_name": "Signal"})

    assert resp.status_code == 200
    names = [e["app_name"] for e in (await client.get("/settings/exclusions")).json()]
    assert "Signal" in names


@pytest.fixture
def no_secret_store():
    """A desktop with no secret store: keyring falls back to its fail backend."""
    import keyring
    from keyring.backends import fail
    keyring.set_keyring(fail.Keyring())  # the autouse memory_keyring fixture restores it


async def test_settings_reports_secret_store(test_client, tmp_home):
    client, _ = test_client
    assert (await client.get("/settings")).json()["secret_store_available"] is True


async def test_settings_reports_missing_secret_store(test_client, tmp_home, no_secret_store):
    client, _ = test_client
    assert (await client.get("/settings")).json()["secret_store_available"] is False


async def test_saving_api_key_without_secret_store_says_why(test_client, tmp_home, no_secret_store):
    from brn_daemon.config import NO_SECRET_STORE_MESSAGE
    client, _ = test_client
    resp = await client.put("/settings", json={"chat_provider": {"model": "m", "api_key": "sk-secret"}})
    assert resp.status_code == 503
    assert resp.json()["detail"] == NO_SECRET_STORE_MESSAGE
    assert not (tmp_home / "config.json").exists()  # nothing saved, not even the model


async def test_settings_without_api_key_save_without_secret_store(test_client, tmp_home, no_secret_store):
    client, _ = test_client
    resp = await client.put("/settings", json={"lan_access": False})
    assert resp.status_code == 200


async def test_resume_asks_for_wayland_screen_sharing_again(test_client, monkeypatch):
    """After screen sharing stopped or the prompt was cancelled, Resume starts it again."""
    from brn_daemon.routes import settings_routes

    started = []
    monkeypatch.setattr(settings_routes, "start_wayland_capture", lambda: started.append(1))
    client, _ = test_client
    assert (await client.post("/settings/paused", params={"paused": True})).status_code == 200
    assert started == []
    assert (await client.post("/settings/paused", params={"paused": False})).status_code == 200
    assert started == [1]
