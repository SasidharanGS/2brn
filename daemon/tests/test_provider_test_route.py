"""POST /settings/test-providers: one chat completion + one embedding with the
saved providers, failures reported as plain sentences. No real network: the
litellm call and the embed client are mocked, and so is the keychain."""
from unittest.mock import AsyncMock, MagicMock, patch

import httpx
import pytest
from httpx import ASGITransport, AsyncClient

from brn_daemon.config import Config, ProviderConfig, save_config

ROUTES = "brn_daemon.routes.settings_routes"


class _StatusError(Exception):
    """Stands in for a provider error carrying an HTTP status (as litellm/openai errors do)."""

    def __init__(self, status_code: int):
        super().__init__(f"HTTP {status_code}")
        self.status_code = status_code


@pytest.fixture
async def client(tmp_home):
    from brn_daemon.main import create_app

    app = create_app()
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as c:
        yield c


@pytest.fixture
def configured(tmp_home):
    save_config(Config(
        chat_provider=ProviderConfig(type="openai", base_url="https://api.openai.com/v1", model="gpt-6-luna"),
        embed_provider=ProviderConfig(type="openai", base_url="http://localhost:11434/v1",
                                      model="nomic-embed-text"),
    ))


def _embed_client(embed: AsyncMock) -> MagicMock:
    fake = MagicMock()
    fake.embed = embed
    fake.aclose = AsyncMock()
    return fake


async def test_both_providers_ok(client, configured):
    completion = AsyncMock(return_value=MagicMock())
    embed = AsyncMock(return_value=[0.1, 0.2])
    fake = _embed_client(embed)
    with patch(f"{ROUTES}.litellm.acompletion", completion), \
         patch(f"{ROUTES}.make_embed_client", return_value=fake), \
         patch(f"{ROUTES}.get_chat_api_key", return_value="sk-test"):
        resp = await client.post("/settings/test-providers")

    assert resp.status_code == 200
    assert resp.json() == {"chat": {"ok": True, "error": None}, "embed": {"ok": True, "error": None}}
    kwargs = completion.await_args.kwargs
    assert kwargs["model"] == "openai/gpt-6-luna"
    assert kwargs["api_key"] == "sk-test"
    assert kwargs["base_url"] == "https://api.openai.com/v1"
    embed.assert_awaited_once()
    fake.aclose.assert_awaited_once()


async def test_unconfigured_providers_make_no_calls(client, tmp_home):
    completion = AsyncMock()
    with patch(f"{ROUTES}.litellm.acompletion", completion), \
         patch(f"{ROUTES}.make_embed_client") as make_embed:
        resp = await client.post("/settings/test-providers")

    body = resp.json()
    assert body["chat"] == {"ok": False, "error": "No chat model is set up yet."}
    assert body["embed"] == {"ok": False, "error": "No embedding model is set up yet."}
    completion.assert_not_called()
    make_embed.assert_not_called()


@pytest.mark.parametrize(("status", "phrase"), [
    (401, "API key was rejected"),
    (403, "API key was rejected"),
    (404, 'model "gpt-6-luna" was not found'),
    (429, "no credit left"),
])
async def test_chat_errors_are_plain(client, configured, status, phrase):
    fake = _embed_client(AsyncMock(return_value=[0.1]))
    with patch(f"{ROUTES}.litellm.acompletion", AsyncMock(side_effect=_StatusError(status))), \
         patch(f"{ROUTES}.make_embed_client", return_value=fake), \
         patch(f"{ROUTES}.get_chat_api_key", return_value="sk-bad"):
        body = (await client.post("/settings/test-providers")).json()

    assert body["chat"]["ok"] is False
    assert phrase in body["chat"]["error"]
    assert body["embed"]["ok"] is True


async def test_unreachable_embed_server_is_plain(client, configured):
    fake = _embed_client(AsyncMock(side_effect=httpx.ConnectError("connection refused")))
    with patch(f"{ROUTES}.litellm.acompletion", AsyncMock(return_value=MagicMock())), \
         patch(f"{ROUTES}.make_embed_client", return_value=fake), \
         patch(f"{ROUTES}.get_chat_api_key", return_value=None):
        body = (await client.post("/settings/test-providers")).json()

    assert body["embed"] == {
        "ok": False,
        "error": "Couldn't connect to http://localhost:11434/v1. "
                 "Check the address, and that the app is running.",
    }
    fake.aclose.assert_awaited_once()


async def test_unknown_error_is_truncated(client, configured):
    fake = _embed_client(AsyncMock(side_effect=ValueError("x" * 1000)))
    with patch(f"{ROUTES}.litellm.acompletion", AsyncMock(return_value=MagicMock())), \
         patch(f"{ROUTES}.make_embed_client", return_value=fake), \
         patch(f"{ROUTES}.get_chat_api_key", return_value=None):
        body = (await client.post("/settings/test-providers")).json()

    assert body["embed"]["error"].startswith("The provider returned an error: xxx")
    assert len(body["embed"]["error"]) == 300
