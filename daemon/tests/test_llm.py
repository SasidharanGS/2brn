"""The AI client, against a local server that speaks both protocols (conftest.StubProvider)."""

import asyncio
import json
from contextlib import aclosing
from unittest.mock import AsyncMock, MagicMock, patch

import httpx2
import openai
import pytest
from conftest import Reply

from brn_daemon.config import Config, ProviderConfig, save_config
from brn_daemon.llm import (
    ChatClient,
    ProviderNotSetUp,
    _proxy,
    _Turns,
    api_url,
    is_rejection,
    parse_json_object,
)

HI = [{"role": "user", "content": "hi"}]
both_protocols = pytest.mark.parametrize("protocol", ["openai", "ollama"])


@pytest.fixture
def no_waiting():
    with patch("brn_daemon.llm.asyncio.sleep", AsyncMock()) as sleep:
        yield sleep


async def _streamed(client: ChatClient) -> list[str]:
    return [piece async for piece in client.stream(HI)]


# ── Where requests go ────────────────────────────────────────────────────────


@pytest.mark.parametrize(
    ("provider_type", "saved", "used"),
    [
        # No address: the provider's documented OpenAI-compatible one.
        ("openai", "", "https://api.openai.com/v1"),
        ("anthropic", "", "https://api.anthropic.com/v1"),
        ("groq", "", "https://api.groq.com/openai/v1"),
        ("together", "", "https://api.together.ai/v1"),
        ("cohere", "", "https://api.cohere.ai/compatibility/v1"),
        ("ollama", "", "http://localhost:11434"),
        # The user's own address wins.
        ("groq", "https://proxy.example/groq/v1/", "https://proxy.example/groq/v1"),
        ("openai_compatible", "http://localhost:1234", "http://localhost:1234"),
        (
            "azure",
            "https://me.openai.azure.com/openai/v1/",
            "https://me.openai.azure.com/openai/v1",
        ),
        # Saved by 0.2.0, which added the path itself.
        ("azure", "https://me.openai.azure.com/", "https://me.openai.azure.com/openai/v1"),
        ("anthropic", "https://api.anthropic.com", "https://api.anthropic.com/v1"),
        # Ollama's own API, however it was set up.
        ("ollama", "http://localhost:11434/v1", "http://localhost:11434"),
        ("openai_compatible", "http://localhost:11434/v1/", "http://localhost:11434"),
        ("ollama", "http://192.168.1.20:11434/", "http://192.168.1.20:11434"),
    ],
)
def test_where_requests_go(provider_type, saved, used):
    assert api_url(provider_type, saved) == used


@pytest.mark.parametrize(
    "settings",
    [
        dict(type="openai_compatible", model="m"),
        dict(type="azure", model="m"),
        dict(type="openai"),
    ],
    ids=["no address", "azure without address", "no model"],
)
async def test_nothing_is_sent_before_the_provider_is_set_up(tmp_home, no_waiting, settings):
    """A new install captures before the user picks a provider: its screens must not go
    to OpenAI because that is the default address."""
    save_config(Config(chat_provider=ProviderConfig(**settings)))
    client = ChatClient()
    with patch.object(httpx2.AsyncClient, "send", AsyncMock()) as send:
        with pytest.raises(ProviderNotSetUp):
            await client.complete(HI)
        with pytest.raises(RuntimeError, match="Chat stream failed: "):
            await _streamed(client)
    send.assert_not_called()
    no_waiting.assert_not_called()


@pytest.mark.parametrize(
    ("url", "proxies", "used"),
    [
        ("https://api.openai.com/v1", {}, None),
        ("https://api.openai.com/v1", {"http": "http://p:1", "https": "http://p:2"}, "http://p:2"),
        ("https://api.openai.com/v1", {"all": "p:3"}, "http://p:3"),
        (
            "https://gateway.corp/v1",
            {"https": "http://p:2"},
            None,
        ),  # one of the system's exceptions
        ("http://localhost:11434", {"http": "http://p:1"}, None),
        ("http://127.0.0.1:1234/v1", {"http": "http://p:1"}, None),
    ],
)
def test_the_systems_proxy(url, proxies, used):
    """A model on this computer is reached directly even when the system doesn't list it
    as an exception: its prompts must not go through a company's proxy."""
    with (
        patch("brn_daemon.llm.getproxies", lambda: proxies),
        patch("brn_daemon.llm.proxy_bypass", lambda host: host == "gateway.corp"),
    ):
        assert _proxy(url) == used


@both_protocols
async def test_a_local_model_answers_whatever_the_proxy(provider, protocol, monkeypatch):
    """httpx2 would not even start with a SOCKS proxy set."""
    for name in ("http_proxy", "https_proxy", "all_proxy"):
        monkeypatch.setenv(name, "socks5://127.0.0.1:1")
    monkeypatch.delenv("no_proxy", raising=False)
    provider.configure(protocol)
    client = ChatClient()
    assert await client.complete(HI) == "ok"
    assert await _streamed(client) == ["ok"]


# ── Requests and replies ─────────────────────────────────────────────────────


async def test_an_openai_style_request(provider, memory_keyring):
    memory_keyring.set_password("2brn", "chat_api_key", "sk-1")
    provider.configure("openai", extra_headers={"X-Team": "a"})
    assert await ChatClient().complete(HI) == "ok"
    [request] = provider.requests
    assert request["path"] == "/v1/chat/completions"
    assert request["body"] == {"model": "m", "messages": HI, "stream": False}
    assert request["headers"]["authorization"] == "Bearer sk-1"
    assert request["headers"]["x-team"] == "a"


async def test_an_ollama_request(provider, memory_keyring):
    memory_keyring.set_password("2brn", "chat_api_key", "k")
    provider.configure("ollama", extra_headers={"X-Team": "a"})
    assert await ChatClient().complete(HI) == "ok"
    [request] = provider.requests
    assert request["path"] == "/api/chat"
    assert request["body"] == {
        "model": "m",
        "messages": HI,
        "stream": False,
        "think": False,
        "options": {"num_ctx": 16384},
    }
    assert request["headers"]["authorization"] == "Bearer k"
    assert request["headers"]["x-team"] == "a"


@both_protocols
async def test_extra_headers_win_over_the_key(provider, protocol):
    provider.configure(protocol, extra_headers={"Authorization": "Basic abc"})
    await ChatClient().complete(HI)
    assert provider.requests[0]["headers"]["authorization"] == "Basic abc"


@both_protocols
async def test_a_streamed_reply_arrives_in_pieces(provider, protocol):
    provider.configure(protocol)
    provider.replies = [Reply(pieces=("Hello", " wörld", "!"))]
    assert await _streamed(ChatClient()) == ["Hello", " wörld", "!"]
    assert provider.requests[0]["body"]["stream"] is True


async def test_reload_moves_everyone_who_shares_the_client(provider):
    provider.configure("openai")
    client = ChatClient()
    complete = client.complete  # what inference, journal, blog and plugins hold
    await complete(HI)
    provider.configure("ollama", model="new")
    client.reload()
    await complete(HI)
    assert [(r["path"], r["body"]["model"]) for r in provider.requests] == [
        ("/v1/chat/completions", "m"),
        ("/api/chat", "new"),
    ]


async def test_a_mistyped_address_fails_the_call_not_the_start(tmp_home, no_waiting):
    save_config(
        Config(
            chat_provider=ProviderConfig(type="openai", base_url="http://localhost:abc", model="m")
        )
    )
    client = ChatClient()
    with pytest.raises(httpx2.InvalidURL):
        await client.complete(HI)


# ── Failures ─────────────────────────────────────────────────────────────────


@both_protocols
@pytest.mark.parametrize("status", [429, 500])
async def test_a_failing_provider_gets_three_requests(provider, protocol, status, no_waiting):
    """The openai SDK would try each of them three times (nine requests)."""
    provider.configure(protocol)
    provider.replies = [Reply(status=status, error="busy")]
    with pytest.raises(openai.APIStatusError):
        await ChatClient().complete(HI)
    assert len(provider.requests) == 3
    assert [call.args for call in no_waiting.await_args_list] == [(1,), (2,)]


@both_protocols
async def test_a_brief_failure_is_got_over(provider, protocol, no_waiting):
    provider.configure(protocol)
    provider.replies = [Reply(status=503), Reply()]
    assert await ChatClient().complete(HI) == "ok"


async def test_a_brief_failure_doesnt_stop_a_chat(provider):
    provider.configure("openai")
    provider.replies = [Reply(status=503), Reply()]
    assert await _streamed(ChatClient()) == ["ok"]


@both_protocols
@pytest.mark.parametrize("status", [400, 422])
async def test_a_refused_request_is_not_repeated(provider, protocol, status):
    """The provider would refuse the same text again (#358)."""
    provider.configure(protocol)
    provider.replies = [Reply(status=status, error="content policy")]
    with pytest.raises(openai.APIStatusError, match="content policy") as refused:
        await ChatClient().complete(HI)
    assert is_rejection(refused.value)
    assert len(provider.requests) == 1


@both_protocols
async def test_an_error_before_the_reply_starts(provider, protocol):
    provider.configure(protocol)
    provider.replies = [Reply(status=400, error="too long")]
    with pytest.raises(RuntimeError, match=r'^Chat stream failed: (\{"error": ")?too long'):
        await _streamed(ChatClient())


@both_protocols
async def test_an_error_in_the_middle_of_a_reply(provider, protocol):
    provider.configure(protocol)
    provider.replies = [Reply(pieces=("You ", "coded"), error="out of memory")]
    got = []
    with pytest.raises(RuntimeError, match="^Chat stream failed: out of memory$"):
        async for piece in ChatClient().stream(HI):
            got.append(piece)
    assert got == ["You ", "coded"]


async def test_an_ollama_reply_that_just_stops_is_an_error(provider):
    provider.configure("ollama")
    provider.replies = [Reply(pieces=("You ",), cut_off=True)]
    with pytest.raises(RuntimeError, match="stopped before the reply was finished"):
        await _streamed(ChatClient())


@both_protocols
async def test_a_silent_provider_is_given_up_on(provider, protocol, no_waiting):
    provider.configure(protocol)
    provider.replies = [Reply(pieces=(), hangs=True)]
    with (
        patch("brn_daemon.llm.CHAT_TIMEOUT_SECONDS", 0.05),
        pytest.raises((openai.APITimeoutError, httpx2.ReadTimeout)),
    ):
        await ChatClient().complete(HI)
    assert len(provider.requests) == 3


async def test_a_reply_without_an_answer_is_an_error(provider, no_waiting):
    """An address without its /v1 can answer with a web page."""
    provider.configure("openai")
    with (
        patch(
            "openai.resources.chat.completions.AsyncCompletions.create",
            AsyncMock(return_value="<html>"),
        ),
        pytest.raises(ValueError, match="empty response"),
    ):
        await ChatClient().complete(HI)


# ── Stopping a reply ─────────────────────────────────────────────────────────


@both_protocols
async def test_stopping_a_reply_closes_the_connection(provider, protocol):
    """It is what makes a local model stop writing."""
    provider.configure(protocol)
    provider.replies = [Reply(pieces=("You",), hangs=True)]
    async with aclosing(ChatClient().stream(HI)) as reply:
        assert await anext(reply) == "You"
    async with asyncio.timeout(5):
        await provider.client_left.wait()


@both_protocols
async def test_a_chat_client_that_leaves_stops_the_model(provider, protocol, db):
    from brn_daemon.chat import ChatService
    from brn_daemon.main import create_app

    provider.configure(protocol)
    provider.replies = [Reply(pieces=("You",), hangs=True)]
    client = ChatClient()
    app = create_app()
    app.state.context.chat_service = ChatService(
        chat_fn=client.complete,
        stream_fn=client.stream,
        search_index=MagicMock(search=AsyncMock(return_value=[])),
    )
    question = json.dumps({"question": "what did I do?"}).encode()
    sent, answered = [{"type": "http.request", "body": question}], asyncio.Event()

    async def receive():
        if sent:
            return sent.pop()
        await answered.wait()
        return {"type": "http.disconnect"}

    async def send(message):
        if b"You" in message.get("body", b""):
            answered.set()

    async with asyncio.timeout(5):
        await app(
            {
                "type": "http",
                "asgi": {"version": "3.0", "spec_version": "2.3"},
                "http_version": "1.1",
                "method": "POST",
                "scheme": "http",
                "path": "/chat",
                "raw_path": b"/chat",
                "query_string": b"",
                "root_path": "",
                "headers": [(b"content-type", b"application/json")],
                "client": ("127.0.0.1", 1),
                "server": ("127.0.0.1", 7842),
            },
            receive,
            send,
        )
        await provider.client_left.wait()


# ── Reasoning ────────────────────────────────────────────────────────────────


async def test_a_provider_that_refuses_no_reasoning_is_asked_once(provider):
    provider.configure("openai_compatible")
    provider.replies = [Reply(status=400, error="unknown field reasoning_effort"), Reply()]
    client = ChatClient()
    assert await client.complete(HI) == "ok"
    assert await _streamed(client) == ["ok"]
    assert [r["body"].get("reasoning_effort") for r in provider.requests] == ["none", None, None]


async def test_a_refused_prompt_doesnt_turn_reasoning_back_on(provider):
    """A refusal of the prompt itself comes both ways, so it says nothing about the setting."""
    provider.configure("openai_compatible")
    provider.replies = [Reply(status=400, error="content policy")]
    client = ChatClient()
    for _ in range(2):
        with pytest.raises(openai.BadRequestError):
            await client.complete(HI)
    assert [r["body"].get("reasoning_effort") for r in provider.requests] == [
        "none",
        None,
        "none",
        None,
    ]


@pytest.mark.parametrize(
    ("pieces", "reply"),
    [
        (("<thi", "nk>hmm", " {", "</think>", "\n\nYou", " coded."), "You coded."),
        (("<", "b>bold"), "<b>bold"),
        (("5 < 6", " <think>"), "5 < 6 <think>"),
        (("<think>never ends",), ""),
    ],
)
@both_protocols
async def test_reasoning_inside_the_reply_is_left_out(provider, protocol, pieces, reply):
    provider.configure(protocol)
    provider.replies = [Reply(pieces=pieces)]
    assert "".join(await _streamed(ChatClient())) == reply


@both_protocols
async def test_reasoning_inside_a_whole_reply_is_left_out(provider, protocol):
    provider.configure(protocol)
    provider.replies = [Reply(pieces=("<think>a\nb</think>\nHi",))]
    assert await ChatClient().complete(HI) == "Hi"


@pytest.mark.parametrize(
    "text",
    [
        '{"a": {"b": 1}}',
        '```json\n{"a": {"b": 1}}\n```',
        'Sure! {"a": {"b": 1}} Hope that helps {}',
        '<think>maybe {"a": 2}</think>{"a": {"b": 1}}',
    ],
)
def test_json_is_found_whatever_surrounds_it(text):
    assert parse_json_object(text) == {"a": {"b": 1}}


@pytest.mark.parametrize("text", ["", "I can't do that", '{"a": 1', "[1]"])
def test_no_json_object_raises(text):
    with pytest.raises(ValueError):
        parse_json_object(text)


async def test_local_model_gets_one_request_at_a_time_and_chat_goes_first(tmp_home):
    save_config(Config(chat_provider=ProviderConfig(type="ollama", model="m")))
    client = ChatClient()
    log, running, most = [], 0, 0

    async def fake_reply(messages, _timeout):
        nonlocal running, most
        running += 1
        most = max(most, running)
        await asyncio.sleep(0.02)
        running -= 1
        log.append(messages)
        return ""

    async def fake_deltas(_messages):
        await asyncio.sleep(0.1)
        log.append("chat")
        yield "x"

    with patch.object(client, "_reply", fake_reply), patch.object(client, "_deltas", fake_deltas):
        captures = [asyncio.create_task(client.complete(i)) for i in range(4)]
        await asyncio.sleep(0.01)  # the first is running
        assert [c async for c in client.stream("q")] == ["x"]
        await asyncio.gather(*captures)
    assert most == 1
    assert log == [0, "chat", 1, 2, 3]


async def test_stopping_a_chat_lets_classification_continue():
    turns = _Turns()
    with pytest.raises(asyncio.CancelledError):
        async with turns.chat():
            raise asyncio.CancelledError
    async with asyncio.timeout(1):
        async with turns.background():
            pass
