"""Tests for the mobile-companion daemon bridge.

Covers the opt-in ``lan_access`` config, the ``/connection-info`` endpoint, the
settings round-trip, and note ingestion (persist / list / delete, plus the
best-effort embedding path).
"""
from unittest.mock import AsyncMock, MagicMock

import pytest
from httpx import ASGITransport, AsyncClient

from brn_daemon.config import Config, load_config, save_config
from brn_daemon.db import init_db
from brn_daemon.routes import connection_info


@pytest.fixture
async def client(tmp_home, monkeypatch):
    # No real network lookups: resolving the machine's own hostname can block for
    # half a minute where it doesn't resolve (as on macOS CI runners).
    monkeypatch.setattr(connection_info, "_lan_ipv4_addresses", lambda: ["192.168.1.20"])
    await init_db()
    from brn_daemon.main import create_app

    # Each app gets its own AppContext, so there's no cross-test leakage to reset:
    # embed_client / chroma_store default to None until a test wires them via client.ctx.
    app = create_app()
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as c:
        c.ctx = app.state.context
        yield c


# ── config ────────────────────────────────────────────────────────────────────

def test_config_lan_access_defaults_false(tmp_home):
    assert load_config().lan_access is False


def test_config_lan_access_round_trips(tmp_home):
    cfg = Config()
    cfg.lan_access = True
    save_config(cfg)
    assert load_config().lan_access is True


# ── /connection-info ────────────────────────────────────────────────────────────

async def test_connection_info_shape(client):
    resp = await client.get("/connection-info")
    assert resp.status_code == 200
    data = resp.json()
    assert set(data) >= {"hostname", "port", "lan_access", "lan_urls"}
    assert data["port"] == 7842
    assert data["lan_access"] is False
    assert isinstance(data["lan_urls"], list)
    for url in data["lan_urls"]:
        assert url.startswith("http://") and url.endswith(":7842")
        assert "127.0.0.1" not in url


async def test_connection_info_reports_restart_needed_after_enabling(client, monkeypatch):
    # Saved setting is on, but this process was started loopback-only (no bind env):
    # the UI must be able to tell "configured" from "actually reachable".
    monkeypatch.setattr(connection_info, "BOUND_HOST", None)
    cfg = load_config()
    cfg.lan_access = True
    save_config(cfg)
    data = (await client.get("/connection-info")).json()
    assert data["lan_configured"] is True
    assert data["lan_access"] is False


async def test_connection_info_reports_actual_lan_bind(client, monkeypatch):
    monkeypatch.setattr(connection_info, "BOUND_HOST", "0.0.0.0")
    cfg = load_config()
    cfg.lan_access = True
    save_config(cfg)
    data = (await client.get("/connection-info")).json()
    assert data["lan_access"] is True
    assert data["lan_configured"] is True


@pytest.mark.parametrize("lan_access,expected", [(False, "127.0.0.1"), (True, "0.0.0.0")])
def test_entry_point_bound_host_survives_uvicorn_reimport(tmp_path, lan_access, expected):
    """`python -m brn_daemon.main` records its bind host before uvicorn re-imports the
    module by name; the re-imported app must see that value (same process, shared
    sys.modules). Simulated by swapping shutdown.serve for a stub that imports the app
    the way uvicorn does and reports BOUND_HOST — no server or port needed."""
    import json
    import os
    import subprocess
    import sys

    (tmp_path / "config.json").write_text(json.dumps({"lan_access": lan_access}))
    script = (
        "import importlib, runpy\n"
        "from brn_daemon import shutdown\n"
        "def fake_serve(config):\n"
        "    importlib.import_module(config.app.split(':')[0])\n"
        "    from brn_daemon.routes import connection_info\n"
        "    print('BOUND', connection_info.BOUND_HOST, config.host)\n"
        "shutdown.serve = fake_serve\n"
        "runpy.run_module('brn_daemon.main', run_name='__main__')\n"
    )
    env = {**os.environ, "BRN_HOME": str(tmp_path)}
    out = subprocess.run(
        [sys.executable, "-c", script], env=env, capture_output=True, text=True, timeout=120
    )
    assert out.returncode == 0, out.stderr[-2000:]
    line = next(ln for ln in out.stdout.splitlines() if ln.startswith("BOUND"))
    assert line == f"BOUND {expected} {expected}"


async def test_connection_info_loopback_bind_is_not_lan(client, monkeypatch):
    monkeypatch.setattr(connection_info, "BOUND_HOST", "127.0.0.1")
    data = (await client.get("/connection-info")).json()
    assert data["lan_access"] is False
    assert data["lan_configured"] is False


# ── /settings lan_access ────────────────────────────────────────────────────────

async def test_settings_exposes_lan_access(client):
    resp = await client.get("/settings")
    assert resp.status_code == 200
    assert resp.json()["lan_access"] is False


async def test_settings_put_toggles_lan_access(client):
    resp = await client.put("/settings", json={"lan_access": True})
    assert resp.status_code == 200
    resp = await client.get("/settings")
    assert resp.json()["lan_access"] is True
    assert load_config().lan_access is True


# ── /ingest/note ────────────────────────────────────────────────────────────────

async def test_ingest_note_persists_without_embedding(client):
    resp = await client.post(
        "/ingest/note",
        json={
            "text": "Remember to read the RAG paper",
            "title": "RAG paper",
            "source_url": "https://example.com/rag",
            "tags": "ml,reading",
        },
    )
    assert resp.status_code == 200
    body = resp.json()
    assert body["ok"] is True
    assert body["embedded"] is False  # no embed client wired
    assert isinstance(body["id"], int)


async def test_ingest_note_rejects_whitespace_text(client):
    resp = await client.post("/ingest/note", json={"text": "   "})
    assert resp.status_code == 400


async def test_ingest_note_rejects_missing_text(client):
    resp = await client.post("/ingest/note", json={"title": "no text"})
    assert resp.status_code == 422


async def test_list_and_delete_notes(client):
    r1 = await client.post("/ingest/note", json={"text": "first note"})
    r2 = await client.post("/ingest/note", json={"text": "second note"})
    id1, id2 = r1.json()["id"], r2.json()["id"]

    listing = await client.get("/ingest/notes")
    assert listing.status_code == 200
    notes = listing.json()
    assert {n["id"] for n in notes} >= {id1, id2}
    assert notes[0]["id"] == id2  # newest first

    dele = await client.delete(f"/ingest/notes/{id1}")
    assert dele.status_code == 200
    listing2 = await client.get("/ingest/notes")
    assert id1 not in {n["id"] for n in listing2.json()}


async def test_delete_missing_note_404(client):
    resp = await client.delete("/ingest/notes/999999")
    assert resp.status_code == 404


async def test_ingest_note_embeds_when_clients_present(client):
    fake_embed = MagicMock()
    fake_embed.embed = AsyncMock(return_value=[0.1, 0.2, 0.3])
    fake_chroma = MagicMock()
    fake_chroma.add_note = AsyncMock()
    client.ctx.embed_client = fake_embed
    client.ctx.chroma_store = fake_chroma

    resp = await client.post("/ingest/note", json={"text": "embed me", "title": "T"})
    assert resp.status_code == 200
    assert resp.json()["embedded"] is True
    fake_embed.embed.assert_awaited_once()
    fake_chroma.add_note.assert_awaited_once()


# ── /ingest/note idempotency (client_id) ────────────────────────────────────────

async def test_ingest_note_same_client_id_returns_existing_note(client):
    fake_embed = MagicMock()
    fake_embed.embed = AsyncMock(return_value=[0.1, 0.2, 0.3])
    fake_chroma = MagicMock()
    fake_chroma.add_note = AsyncMock()
    client.ctx.embed_client = fake_embed
    client.ctx.chroma_store = fake_chroma
    note = {"text": "captured on the phone", "client_id": "7f0c2a52-uuid"}

    first = await client.post("/ingest/note", json=note)
    retry = await client.post("/ingest/note", json=note)

    assert first.status_code == retry.status_code == 200
    assert retry.json() == first.json()  # same id, same embedded flag
    listing = (await client.get("/ingest/notes")).json()
    assert [n["id"] for n in listing].count(first.json()["id"]) == 1
    assert len(listing) == 1
    fake_embed.embed.assert_awaited_once()  # the retry doesn't re-embed


async def test_ingest_note_without_client_id_always_inserts(client):
    r1 = await client.post("/ingest/note", json={"text": "same text"})
    r2 = await client.post("/ingest/note", json={"text": "same text"})
    r3 = await client.post("/ingest/note", json={"text": "same text", "client_id": "  "})
    assert len({r1.json()["id"], r2.json()["id"], r3.json()["id"]}) == 3


async def test_ingest_note_distinct_client_ids_insert_separately(client):
    r1 = await client.post("/ingest/note", json={"text": "a", "client_id": "id-1"})
    r2 = await client.post("/ingest/note", json={"text": "a", "client_id": "id-2"})
    assert r1.json()["id"] != r2.json()["id"]


async def test_ingest_note_rejects_overlong_client_id(client):
    resp = await client.post("/ingest/note", json={"text": "x", "client_id": "c" * 101})
    assert resp.status_code == 422


async def test_ingest_note_concurrent_duplicate_returns_winner(client, monkeypatch):
    """If the pre-check misses (a concurrent post inserted in between), the unique
    index rejects the second insert and the route returns the winner's row."""
    from brn_daemon.routes import ingest as ingest_routes

    winner = await client.post("/ingest/note", json={"text": "w", "client_id": "race"})
    real_lookup = ingest_routes._note_for_client_id
    calls = {"n": 0}

    async def miss_first_lookup(conn, client_id):
        calls["n"] += 1
        return None if calls["n"] == 1 else await real_lookup(conn, client_id)

    monkeypatch.setattr(ingest_routes, "_note_for_client_id", miss_first_lookup)
    loser = await client.post("/ingest/note", json={"text": "w", "client_id": "race"})

    assert loser.status_code == 200
    assert loser.json()["id"] == winner.json()["id"]
    assert calls["n"] == 2
    assert len((await client.get("/ingest/notes")).json()) == 1


async def test_init_db_adds_client_id_to_existing_shared_notes(tmp_home):
    """A database created before client_id existed gains the column and unique index."""
    import aiosqlite

    from brn_daemon.db import get_db_path

    get_db_path().parent.mkdir(parents=True, exist_ok=True)
    async with aiosqlite.connect(get_db_path()) as conn:
        await conn.execute(
            "CREATE TABLE shared_notes (id INTEGER PRIMARY KEY AUTOINCREMENT, title TEXT, "
            "text TEXT NOT NULL, source_url TEXT, tags TEXT, "
            "source TEXT NOT NULL DEFAULT 'mobile-share', chroma_id TEXT, "
            "embedded INTEGER NOT NULL DEFAULT 0, created_at DATETIME NOT NULL)"
        )
        await conn.execute(
            "INSERT INTO shared_notes (text, created_at) VALUES ('old note', '2026-06-01T00:00:00')"
        )
        await conn.commit()

    await init_db()

    async with aiosqlite.connect(get_db_path()) as conn:
        cols = {r[1] for r in await (await conn.execute("PRAGMA table_info(shared_notes)")).fetchall()}
        indexes = {
            r[1] for r in await (await conn.execute("PRAGMA index_list(shared_notes)")).fetchall()
        }
        old = await (await conn.execute("SELECT client_id FROM shared_notes")).fetchall()
    assert "client_id" in cols
    assert "idx_shared_notes_client_id" in indexes
    assert old == [(None,)]  # existing rows are untouched


# ── pairing helper ──────────────────────────────────────────────────────────────

def test_build_pairing_url_encoding():
    from brn_daemon.pair import build_pairing_url

    url = build_pairing_url("http://192.168.1.23:7842", "tok EN/3")
    assert url.startswith("twobrn://pair?u=")
    assert "u=http%3A%2F%2F192.168.1.23%3A7842" in url
    assert "t=tok%20EN%2F3" in url


# ── /ingest/note edge cases ─────────────────────────────────────────────────────

async def test_ingest_note_strips_whitespace_but_keeps_content(client):
    """Text with leading/trailing whitespace is accepted after stripping."""
    resp = await client.post("/ingest/note", json={"text": "  hello world  "})
    assert resp.status_code == 200
    assert resp.json()["ok"] is True


async def test_ingest_note_very_long_text(client):
    """Notes over 10 000 chars should persist without error."""
    long_text = "x" * 15_000
    resp = await client.post("/ingest/note", json={"text": long_text})
    assert resp.status_code == 200


async def test_list_notes_limit_clamped(client):
    """Limit values out of [1, 200] are clamped, not rejected."""
    for i in range(5):
        await client.post("/ingest/note", json={"text": f"note {i}"})
    resp_low = await client.get("/ingest/notes?limit=0")
    assert resp_low.status_code == 200
    assert len(resp_low.json()) == 1  # clamped to 1

    resp_high = await client.get("/ingest/notes?limit=9999")
    assert resp_high.status_code == 200


async def test_ingest_note_optional_fields_nullable(client):
    """title, source_url, tags are all nullable; response fields are present."""
    resp = await client.post("/ingest/note", json={"text": "minimal note"})
    data = resp.json()
    assert data["ok"] is True
    listing = await client.get("/ingest/notes")
    note = next(n for n in listing.json() if n["id"] == data["id"])
    assert note["title"] is None
    assert note["source_url"] is None
    assert note["tags"] is None


async def test_delete_note_removes_from_listing(client):
    """After delete the note no longer appears in GET /ingest/notes."""
    r = await client.post("/ingest/note", json={"text": "to be deleted"})
    note_id = r.json()["id"]
    del_resp = await client.delete(f"/ingest/notes/{note_id}")
    assert del_resp.json()["ok"] is True
    ids = {n["id"] for n in (await client.get("/ingest/notes")).json()}
    assert note_id not in ids


async def test_ingest_note_chroma_delete_best_effort(client):
    """If Chroma delete raises, the HTTP response is still 200."""
    fake_embed = MagicMock()
    fake_embed.embed = AsyncMock(return_value=[0.1] * 3)
    fake_chroma = MagicMock()
    fake_chroma.add_note = AsyncMock()
    fake_chroma.note_collection = MagicMock()
    fake_chroma.note_collection.delete.side_effect = RuntimeError("chroma down")
    client.ctx.embed_client = fake_embed
    client.ctx.chroma_store = fake_chroma

    r = await client.post("/ingest/note", json={"text": "embed then delete"})
    note_id = r.json()["id"]
    del_resp = await client.delete(f"/ingest/notes/{note_id}")
    assert del_resp.status_code == 200
    assert del_resp.json()["ok"] is True


# ── pair.py edge cases ──────────────────────────────────────────────────────────

def test_build_pairing_url_minimal():
    from brn_daemon.pair import build_pairing_url
    url = build_pairing_url("http://192.168.0.1:7842", "simpletoken")
    assert url.startswith("twobrn://pair?u=")
    assert "t=simpletoken" in url


def test_build_pairing_url_special_chars_in_token():
    from brn_daemon.pair import build_pairing_url
    url = build_pairing_url("http://10.0.0.1:7842", "a+b=c&d")
    assert "a+b=c&d" not in url
    assert "a%2Bb%3Dc%26d" in url


# ── /connection-info extended ───────────────────────────────────────────────────

async def test_connection_info_lan_access_true_reflected(client, monkeypatch):
    """Enabling lan_access via PUT /settings shows as configured immediately, but the
    daemon only becomes reachable (lan_access) after a restart rebinds it."""
    monkeypatch.setattr(connection_info, "BOUND_HOST", None)
    await client.put("/settings", json={"lan_access": True})
    data = (await client.get("/connection-info")).json()
    assert data["lan_configured"] is True
    assert data["lan_access"] is False


async def test_connection_info_hostname_non_empty(client):
    resp = await client.get("/connection-info")
    assert resp.json()["hostname"]  # non-empty string


async def test_connection_info_lan_urls_all_valid(client):
    """Every url in lan_urls starts with http:// and ends with :7842."""
    resp = await client.get("/connection-info")
    for url in resp.json()["lan_urls"]:
        assert url.startswith("http://"), f"Bad url: {url}"
        assert url.endswith(":7842"), f"Bad url: {url}"
        assert "127.0.0.1" not in url
