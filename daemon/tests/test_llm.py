import asyncio
import pytest
from unittest.mock import AsyncMock, MagicMock, patch
from brn_daemon.llm import chat_complete, chat_stream, make_chat_kwargs


def test_make_chat_kwargs_openai_compatible():
    kwargs = make_chat_kwargs(
        provider_type="openai_compatible",
        base_url="http://localhost:9999/v1",
        api_key="mykey",
        model="GPT_5_2",
        extra_headers={},
    )
    assert kwargs["model"] == "openai/GPT_5_2"
    assert kwargs["api_key"] == "mykey"
    assert kwargs["base_url"] == "http://localhost:9999/v1"


def test_make_chat_kwargs_anthropic():
    kwargs = make_chat_kwargs(
        provider_type="anthropic",
        base_url="https://example.com/anthropic/v1",
        api_key="sk-ant-xyz",
        model="claude-sonnet-4-6",
        extra_headers={"api-key": "sk-ant-xyz"},
    )
    assert kwargs["model"] == "anthropic/claude-sonnet-4-6"
    assert kwargs["extra_headers"] == {"api-key": "sk-ant-xyz"}


def test_make_chat_kwargs_ollama():
    kwargs = make_chat_kwargs(
        provider_type="ollama",
        base_url="http://localhost:11434",
        api_key="",
        model="llama3",
        extra_headers={},
    )
    assert kwargs["model"] == "ollama_chat/llama3"


async def test_chat_complete_returns_string():
    mock_resp = MagicMock()
    mock_resp.choices = [MagicMock()]
    mock_resp.choices[0].message.content = "hello"
    with patch("brn_daemon.llm.litellm.acompletion", AsyncMock(return_value=mock_resp)):
        result = await chat_complete(
            messages=[{"role": "user", "content": "hi"}],
            provider_type="openai_compatible",
            base_url="http://localhost:9999/v1",
            api_key="1",
            model="GPT_5_2",
            extra_headers={},
        )
    assert result == "hello"


async def test_chat_complete_retries_on_failure():
    call_count = 0
    async def flaky(*args, **kwargs):
        nonlocal call_count
        call_count += 1
        if call_count < 3:
            raise Exception("rate limit")
        mock_resp = MagicMock()
        mock_resp.choices = [MagicMock()]
        mock_resp.choices[0].message.content = "ok"
        return mock_resp
    with patch("brn_daemon.llm.litellm.acompletion", flaky):
        with patch("brn_daemon.llm.asyncio.sleep", AsyncMock()):
            result = await chat_complete(
                messages=[{"role": "user", "content": "hi"}],
                provider_type="openai_compatible",
                base_url="http://localhost:9999/v1",
                api_key="1",
                model="GPT_5_2",
                extra_headers={},
            )
    assert result == "ok"
    assert call_count == 3


async def test_chat_stream_yields_chunks():
    async def mock_stream():
        chunks = ["Hello", " world", "!"]
        for c in chunks:
            chunk = MagicMock()
            chunk.choices = [MagicMock()]
            chunk.choices[0].delta.content = c
            yield chunk

    with patch("brn_daemon.llm.litellm.acompletion", AsyncMock(return_value=mock_stream())):
        results = []
        async for chunk in chat_stream(
            messages=[{"role": "user", "content": "hi"}],
            provider_type="openai_compatible",
            base_url="http://localhost:9999/v1",
            api_key="1",
            model="GPT_5_2",
            extra_headers={},
        ):
            results.append(chunk)
    assert results == ["Hello", " world", "!"]


async def test_chat_stream_raises_on_exception():
    """chat_stream must raise RuntimeError when the provider call fails, not yield an error string."""
    import litellm
    from brn_daemon.llm import chat_stream

    with patch.object(litellm, "acompletion", side_effect=RuntimeError("provider down")):
        gen = chat_stream(
            messages=[{"role": "user", "content": "hi"}],
            provider_type="openai_compatible",
            base_url="http://localhost:1234",
            api_key="test",
            model="test-model",
            extra_headers={},
        )
        with pytest.raises(RuntimeError, match="provider down"):
            async for _ in gen:
                pass


def test_chat_calls_have_a_time_limit():
    """LiteLLM's default is 6000 s: a stalled provider would hold a worker for over
    an hour (review D15)."""
    from brn_daemon.llm import CHAT_TIMEOUT_SECONDS, make_chat_kwargs
    kwargs = make_chat_kwargs("openai", "", "key", "m", {})
    assert kwargs["timeout"] == CHAT_TIMEOUT_SECONDS <= 600


# ── Local models ─────────────────────────────────────────────────────────────

@pytest.fixture(autouse=True)
def _forget_refusals():
    from brn_daemon import llm
    llm._keeps_reasoning.clear()
    yield
    llm._keeps_reasoning.clear()


@pytest.mark.parametrize(("provider_type", "url"), [
    ("ollama", "http://localhost:11434"),
    ("ollama", "http://localhost:11434/v1"),  # what the form used to suggest
    ("openai_compatible", "http://localhost:11434/v1"),  # what the wizard used to save
    ("ollama", "http://192.168.1.20:11434"),
])
def test_ollama_is_called_through_its_own_api(provider_type, url):
    kwargs = make_chat_kwargs(provider_type, url, "", "qwen3:14b", {})
    assert kwargs["model"] == "ollama_chat/qwen3:14b"
    assert kwargs["base_url"] == url.removesuffix("/v1")
    assert kwargs["reasoning_effort"] == "none"
    assert kwargs["num_ctx"] == 16384


def test_cloud_providers_get_no_local_settings():
    for provider in ("openai", "anthropic", "groq"):
        kwargs = make_chat_kwargs(provider, "", "k", "m", {})
        assert not {"num_ctx", "reasoning_effort", "extra_body"} & kwargs.keys()


class _Refused(Exception):
    status_code = 400


def _reply(text: str) -> MagicMock:
    resp = MagicMock()
    resp.choices = [MagicMock()]
    resp.choices[0].message.content = text
    return resp


LM_STUDIO = dict(provider_type="openai_compatible", base_url="http://localhost:1234/v1",
                 api_key="", model="m", extra_headers={})


async def test_a_provider_that_refuses_no_reasoning_is_asked_once():
    calls = []

    async def provider(**kwargs):
        calls.append("extra_body" in kwargs)
        if "extra_body" in kwargs:
            raise _Refused("unknown field reasoning_effort")
        return _reply("ok")

    with patch("brn_daemon.llm.litellm.acompletion", provider):
        for _ in range(2):
            assert await chat_complete(messages=[], **LM_STUDIO) == "ok"
    assert calls == [True, False, False]


async def test_a_refused_prompt_doesnt_turn_reasoning_back_on():
    """A 400 about the prompt itself fails both ways, so it says nothing about the setting."""
    with patch("brn_daemon.llm.litellm.acompletion", AsyncMock(side_effect=_Refused("content policy"))), \
         patch("brn_daemon.llm.asyncio.sleep", AsyncMock()), pytest.raises(_Refused):
        await chat_complete(messages=[], **LM_STUDIO)
    assert "extra_body" in make_chat_kwargs(**LM_STUDIO)


async def _streamed(*deltas: str) -> str:
    async def chunks():
        for d in deltas:
            chunk = MagicMock()
            chunk.choices = [MagicMock()]
            chunk.choices[0].delta.content = d
            yield chunk
    with patch("brn_daemon.llm.litellm.acompletion", AsyncMock(return_value=chunks())):
        return "".join([c async for c in chat_stream(messages=[], **LM_STUDIO)])


async def test_reasoning_inside_the_reply_is_left_out():
    assert await _streamed("<thi", "nk>hmm", " {", "</think>", "\n\nYou", " coded.") == "You coded."
    assert await _streamed("<", "b>bold") == "<b>bold"
    assert await _streamed("5 < 6", " <think>") == "5 < 6 <think>"
    assert await _streamed("<think>never ends") == ""
    with patch("brn_daemon.llm.litellm.acompletion", AsyncMock(return_value=_reply("<think>a\nb</think>\nHi"))):
        assert await chat_complete(messages=[], **LM_STUDIO) == "Hi"


@pytest.mark.parametrize("text", [
    '{"a": {"b": 1}}', '```json\n{"a": {"b": 1}}\n```', 'Sure! {"a": {"b": 1}} Hope that helps {}',
    '<think>maybe {"a": 2}</think>{"a": {"b": 1}}',
])
def test_json_is_found_whatever_surrounds_it(text):
    from brn_daemon.llm import parse_json_object
    assert parse_json_object(text) == {"a": {"b": 1}}


@pytest.mark.parametrize("text", ["", "I can't do that", '{"a": 1', "[1]"])
def test_no_json_object_raises(text):
    from brn_daemon.llm import parse_json_object
    with pytest.raises(ValueError):
        parse_json_object(text)


async def test_local_model_gets_one_request_at_a_time_and_chat_goes_first(tmp_home):
    from brn_daemon import llm
    from brn_daemon.config import Config, ProviderConfig, save_config
    save_config(Config(chat_provider=ProviderConfig(type="ollama", base_url="http://localhost:11434", model="m")))
    complete_fn, stream_fn = llm.make_chat_fn()
    log, running, most = [], 0, 0

    async def fake_complete(messages, **_):
        nonlocal running, most
        running += 1
        most = max(most, running)
        await asyncio.sleep(0.02)
        running -= 1
        log.append(messages)
        return ""

    async def fake_stream(messages, **_):
        await asyncio.sleep(0.1)
        log.append("chat")
        yield "x"

    with patch("brn_daemon.llm.chat_complete", fake_complete), patch("brn_daemon.llm.chat_stream", fake_stream):
        captures = [asyncio.create_task(complete_fn(i)) for i in range(4)]
        await asyncio.sleep(0.01)  # the first is running
        assert [c async for c in stream_fn("q")] == ["x"]
        await asyncio.gather(*captures)
    assert most == 1
    assert log == [0, "chat", 1, 2, 3]


async def test_stopping_a_chat_lets_classification_continue():
    from brn_daemon import llm
    turns = llm._Turns()
    with pytest.raises(asyncio.CancelledError):
        async with turns.chat():
            raise asyncio.CancelledError
    async with asyncio.timeout(1):
        async with turns.background():
            pass


async def test_a_rejected_request_is_not_retried():
    """The provider would refuse the same text again (#358)."""
    call = AsyncMock(side_effect=_Refused("content policy"))
    with patch("brn_daemon.llm.litellm.acompletion", call), pytest.raises(_Refused):
        await chat_complete(messages=[], provider_type="openai", base_url="", api_key="k",
                            model="m", extra_headers={})
    assert call.await_count == 1
