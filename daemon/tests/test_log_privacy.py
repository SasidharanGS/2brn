"""The log must not keep what was on the screen: a provider's error can repeat the request,
and a model's reply describes it."""
import asyncio
import logging
from datetime import date
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

import litellm
import pytest
from httpx import ASGITransport, AsyncClient

from brn_daemon.config import load_config, save_config
from brn_daemon.context import AppContext
from brn_daemon.inference import InferenceQueue, parse_inference_response
from brn_daemon.llm import chat_complete, chat_stream

SECRET = "Re: divorce lawyer appointment"
PROVIDER = dict(provider_type="openai", base_url="", api_key="k", model="m", extra_headers={})


def _refusal() -> litellm.BadRequestError:
    return litellm.BadRequestError(f"can't process: {SECRET}", model="m", llm_provider="openai")


@pytest.fixture(autouse=True)
def log(caplog):
    """Everything logged at any level. Fails the test if the secret text is in it."""
    caplog.set_level(logging.DEBUG)
    yield caplog
    # Not caplog.text: pytest has emptied it by now.
    records = caplog.get_records("call")
    assert records
    assert SECRET not in "\n".join(map(logging.Formatter().format, records))


@pytest.fixture
async def client(tmp_home, db):
    from brn_daemon.main import create_app

    app = create_app()
    app.state.context = AppContext()
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as c:
        c.ctx = app.state.context
        yield c


def test_an_unreadable_reply_is_logged_by_its_length(log):
    reply = f"The user is reading {SECRET}"
    assert parse_inference_response(reply) is None
    assert f"ValueError, {len(reply)} characters" in log.text


@pytest.mark.parametrize(("error", "line"), [
    (_refusal(), "Capture #1: rejected by the provider: BadRequestError, HTTP 400"),
    (ConnectionError(SECRET), "Capture #1: the provider failed: ConnectionError"),
], ids=["rejected", "failed"])
async def test_a_failed_classification(tmp_home, db, log, error, line):
    queue = InferenceQueue(chat_fn=AsyncMock(side_effect=error),
                           db_path_fn=lambda: str(tmp_home / "2brn.db"))
    await queue._process_one(1, "Mail", SECRET, SECRET)
    assert line in log.text


async def test_a_retried_request(log):
    call = AsyncMock(side_effect=litellm.RateLimitError(SECRET, model="m", llm_provider="openai"))
    with patch("brn_daemon.llm.litellm.acompletion", call), \
         patch("brn_daemon.llm.asyncio.sleep", AsyncMock()), pytest.raises(litellm.RateLimitError):
        await chat_complete(messages=[], **PROVIDER)
    assert "retrying in 1s: RateLimitError, HTTP 429" in log.text


async def test_a_failed_chat_reply(client, log):
    client.ctx.chat_service = MagicMock(
        prepare=AsyncMock(return_value=MagicMock(entries=[])),
        stream=lambda _prepared: chat_stream(messages=[], **PROVIDER),
    )
    with patch("brn_daemon.llm.litellm.acompletion", AsyncMock(side_effect=_refusal())):
        resp = await client.post("/chat", json={"question": "what did I read?"})
    assert SECRET in resp.text  # on screen, the user still sees why
    assert "Chat stream failed: BadRequestError, HTTP 400" in log.text


@pytest.mark.parametrize("kind", ["journal", "blog"])
async def test_a_failed_journal_or_blog_post(client, log, kind):
    from brn_daemon import main

    generator = MagicMock(generate=AsyncMock(side_effect=_refusal()))
    setattr(client.ctx, f"{kind}_generator", generator)
    resp = await client.post(f"/{kind}/2026-04-26/generate")
    await getattr(main, f"_{kind}_job")(generator, None, target_date=date(2026, 4, 26))
    assert resp.status_code == 500
    assert log.text.count("BadRequestError, HTTP 400") == 2


async def test_a_failed_provider_check(client, log):
    cfg = load_config()
    cfg.chat_provider.type, cfg.chat_provider.model = "openai", "m"
    save_config(cfg)
    with patch("brn_daemon.llm.litellm.acompletion", AsyncMock(side_effect=_refusal())):
        resp = await client.post("/settings/test-provider")
    assert SECRET in resp.json()["error"]
    assert "Chat provider test failed: BadRequestError, HTTP 400" in log.text


async def test_a_plugin_rule_the_model_cant_read(client, db, log):
    cur = await db.execute("INSERT INTO plugins (name, command) VALUES ('p', 'x')")
    await db.commit()
    client.ctx.plugin_orchestrator = MagicMock(reparse_rule=AsyncMock(side_effect=ValueError(SECRET)))
    rule = {"plugin_id": cur.lastrowid, "title": "t", "rule_text": "a"}
    created = await client.post("/plugin-rules", json=rule)
    url = f"/plugin-rules/{created.json()['id']}"
    await client.put(url, json={"rule_text": "b"})
    await client.post(f"{url}/reparse")
    assert log.text.count("ailed: ValueError") == 3


async def test_what_a_plugin_prints(log):
    from brn_daemon.plugins.mcp_client import MCPClient

    def pipe() -> asyncio.StreamReader:
        reader = asyncio.StreamReader()
        reader.feed_data(f"sending {SECRET}\n".encode())
        reader.feed_eof()
        return reader

    plugin = MCPClient("p", [])
    plugin._proc = SimpleNamespace(stdout=pipe(), stderr=pipe())
    await plugin._read_loop()
    await plugin._drain_stderr()
    assert "MCP non-JSON line (39 bytes)" in log.text


async def test_a_joplin_note(log):
    from brn_daemon.joplin_watcher import JoplinWatcher

    watcher = JoplinWatcher(embed_client=MagicMock(embed_batch=AsyncMock(return_value=[[0.1]])),
                            collection=MagicMock())
    await watcher._embed_note({"id": "n1", "title": SECRET, "body": "text"})
    assert "Joplin note n1" in log.text
