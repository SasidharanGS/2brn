"""POST /settings/test-provider: one chat completion with the saved provider, failures
reported as plain sentences."""

from unittest.mock import patch

import pytest
from conftest import Reply
from httpx import ASGITransport, AsyncClient

from brn_daemon.config import Config, ProviderConfig, save_config
from brn_daemon.llm import ChatClient

both_protocols = pytest.mark.parametrize("protocol", ["openai", "ollama"])


async def _test() -> dict:
    from brn_daemon.main import create_app

    app = create_app()
    app.state.context.chat_client = ChatClient()
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        resp = await client.post("/settings/test-provider")
    assert resp.status_code == 200
    return resp.json()


@both_protocols
async def test_provider_ok(provider, protocol):
    provider.configure(protocol)
    assert await _test() == {"ok": True, "error": None}
    assert len(provider.requests) == 1


@pytest.mark.parametrize(
    ("settings", "error"),
    [
        (dict(type="openai"), "No chat model is set up yet."),
        (
            dict(type="azure", model="m"),
            "This provider needs an address. Enter its Base URL in Settings.",
        ),
    ],
)
async def test_what_is_missing_is_said_plainly(tmp_home, settings, error):
    save_config(Config(chat_provider=ProviderConfig(**settings)))
    assert await _test() == {"ok": False, "error": error}


@both_protocols
@pytest.mark.parametrize(
    ("status", "phrase"),
    [
        (401, "API key was rejected"),
        (403, "API key was rejected"),
        (404, 'model "m" was not found'),
        (429, "no credit left"),
    ],
)
async def test_provider_errors_are_plain(provider, protocol, status, phrase):
    provider.configure(protocol)
    provider.replies = [Reply(status=status)]
    body = await _test()
    assert body["ok"] is False
    assert phrase in body["error"]
    assert len(provider.requests) == 1  # a check isn't retried


@both_protocols
async def test_unreachable_provider_is_plain(tmp_home, protocol, unused_tcp_port):
    url = f"http://127.0.0.1:{unused_tcp_port}"
    save_config(Config(chat_provider=ProviderConfig(type=protocol, base_url=url, model="m")))
    assert (await _test())["error"] == (
        f"Couldn't connect to {url}. Check the address, and that the app is running."
    )


@both_protocols
async def test_a_silent_provider_is_plain(provider, protocol):
    provider.configure(protocol)
    provider.replies = [Reply(hangs=True)]
    with patch("brn_daemon.llm.CHECK_TIMEOUT_SECONDS", 0.05):
        assert "Couldn't connect to " in (await _test())["error"]


async def test_unknown_error_is_the_providers_own_words_cut_short(provider):
    provider.configure("openai")
    provider.replies = [Reply(status=500, error="x" * 1000)]
    body = await _test()
    assert body["error"].startswith("The provider returned an error: xxx")
    assert len(body["error"]) == 300
