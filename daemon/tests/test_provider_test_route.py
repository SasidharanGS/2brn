"""POST /settings/test-provider: one chat completion with the saved provider, failures
reported as plain sentences. No real network: the litellm call and the keychain are mocked."""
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
    ))


def _provider(completion: AsyncMock, key: str | None = "sk-test"):
    """The saved provider's network call and key, faked."""
    return (patch("brn_daemon.llm.litellm.acompletion", completion),
            patch(f"{ROUTES}.get_chat_api_key", return_value=key))


async def _test(client, completion: AsyncMock) -> dict:
    call, key = _provider(completion)
    with call, key:
        resp = await client.post("/settings/test-provider")
    assert resp.status_code == 200
    return resp.json()


async def test_provider_ok(client, configured):
    completion = AsyncMock(return_value=MagicMock())
    assert await _test(client, completion) == {"ok": True, "error": None}
    kwargs = completion.await_args.kwargs
    assert kwargs["model"] == "openai/gpt-6-luna"
    assert kwargs["api_key"] == "sk-test"
    assert kwargs["base_url"] == "https://api.openai.com/v1"


async def test_unconfigured_provider_makes_no_call(client, tmp_home):
    completion = AsyncMock()
    assert await _test(client, completion) == {"ok": False, "error": "No chat model is set up yet."}
    completion.assert_not_called()


@pytest.mark.parametrize(("status", "phrase"), [
    (401, "API key was rejected"),
    (403, "API key was rejected"),
    (404, 'model "gpt-6-luna" was not found'),
    (429, "no credit left"),
])
async def test_provider_errors_are_plain(client, configured, status, phrase):
    body = await _test(client, AsyncMock(side_effect=_StatusError(status)))
    assert body["ok"] is False
    assert phrase in body["error"]


async def test_unreachable_provider_is_plain(client, configured):
    body = await _test(client, AsyncMock(side_effect=httpx.ConnectError("connection refused")))
    assert body["error"] == ("Couldn't connect to https://api.openai.com/v1. "
                             "Check the address, and that the app is running.")


async def test_unknown_error_is_truncated(client, configured):
    body = await _test(client, AsyncMock(side_effect=ValueError("x" * 1000)))
    assert body["error"].startswith("The provider returned an error: xxx")
    assert len(body["error"]) == 300
