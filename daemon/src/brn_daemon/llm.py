import asyncio
import json
import logging
import re
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager, nullcontext
from typing import Any
from urllib.parse import urlsplit

import litellm

litellm.drop_params = True  # silently drop unsupported params per provider

logger = logging.getLogger(__name__)

_MAX_RETRIES = 3

OLLAMA_PORT = 11434
# Asked for on every call. Ollama's own default can be 4096 on a computer with less memory,
# and it silently cuts what doesn't fit; a busy day's chat or journal needs about 11,000.
OLLAMA_CONTEXT_TOKENS = 16384

# (base_url, model) of OpenAI-compatible providers that refused `reasoning_effort: none`.
_keeps_reasoning: set[tuple[str, str]] = set()

# Per call. LiteLLM's own default is 6000 s, so a provider that stalls would hold an
# inference worker for well over an hour. Five minutes still lets a slow local model
# write a long journal.
CHAT_TIMEOUT_SECONDS = 300

_PROVIDER_PREFIX = {
    "openai_compatible": "openai",
    "openai": "openai",
    "anthropic": "anthropic",
    "azure": "azure",
    "ollama": "ollama_chat",
    "groq": "groq",
    "together": "together_ai",
    "cohere": "cohere",
}


def make_chat_kwargs(
    provider_type: str,
    base_url: str,
    api_key: str,
    model: str,
    extra_headers: dict,
) -> dict:
    """Build kwargs dict for litellm.acompletion()."""
    if _is_ollama(provider_type, base_url):
        # Its own API, not the OpenAI-style one, which can't set the context size.
        provider_type, base_url = "ollama", re.sub(r"/v1/?$", "", base_url)
    prefix = _PROVIDER_PREFIX.get(provider_type, "openai")
    kwargs: dict = {
        "model": f"{prefix}/{model}",
        "api_key": api_key or "no-key",
        "timeout": CHAT_TIMEOUT_SECONDS,
    }
    if base_url:
        kwargs["base_url"] = base_url
    if extra_headers:
        kwargs["extra_headers"] = extra_headers
    if provider_type == "ollama":
        kwargs |= {"num_ctx": OLLAMA_CONTEXT_TOKENS, "reasoning_effort": "none"}
    elif provider_type == "openai_compatible" and (base_url, model) not in _keeps_reasoning:
        # In the body: LiteLLM drops the plain parameter for models it doesn't know.
        kwargs["extra_body"] = {"reasoning_effort": "none"}
    return kwargs


def _is_ollama(provider_type: str, base_url: str) -> bool:
    """Ollama, also when it was set up by its OpenAI-style address (as the setup wizard
    did up to 0.2.0)."""
    return provider_type == "ollama" or (
        provider_type == "openai_compatible" and re.search(rf":{OLLAMA_PORT}(/|$)", base_url) is not None
    )


def runs_locally(provider_type: str, base_url: str) -> bool:
    """Whether the model runs on this computer (or is Ollama elsewhere), where one request
    at a time is all it can do."""
    return _is_ollama(provider_type, base_url) or urlsplit(base_url).hostname in (
        "localhost", "127.0.0.1", "::1",
    )


def is_rejection(exc: Exception) -> bool:
    """The provider refused this very request (its content policy, or too long), so the
    same request will be refused again. Anything else may pass later."""
    return getattr(exc, "status_code", None) in (400, 422)


def describe_error(exc: Exception) -> str:
    """A failed AI call for the log: the kind of error and the HTTP status, if any. Not the
    message, which can repeat the request, with text from the screen in it."""
    status = getattr(exc, "status_code", None)
    return f"{type(exc).__name__}, HTTP {status}" if status else type(exc).__name__


async def complete(kwargs: dict) -> Any:
    """One LiteLLM call. If the provider refuses to be told not to reason, ask again
    without that, and don't tell it again."""
    try:
        return await litellm.acompletion(**kwargs)
    except Exception as exc:
        if "extra_body" not in kwargs or not is_rejection(exc):
            raise
        plain = {k: v for k, v in kwargs.items() if k != "extra_body"}
        resp = await litellm.acompletion(**plain)
        _keeps_reasoning.add((kwargs.get("base_url", ""), kwargs["model"].split("/", 1)[1]))
        return resp


_THINKING = re.compile(r"^\s*<think>.*?</think>\s*", re.DOTALL)


def parse_json_object(text: str) -> dict[str, Any]:
    """The JSON object in a model's reply, whatever it wrote around it (small models add
    code fences, a sentence or their reasoning). Raises ValueError if there isn't one."""
    text = _THINKING.sub("", text)
    start = text.find("{")
    if start < 0:
        raise ValueError("no JSON object in the reply")
    obj, _ = json.JSONDecoder().raw_decode(text[start:])
    return obj


async def chat_complete(
    messages: list[dict],
    provider_type: str,
    base_url: str,
    api_key: str,
    model: str,
    extra_headers: dict,
) -> str:
    kwargs = make_chat_kwargs(provider_type, base_url, api_key, model, extra_headers)
    kwargs["messages"] = messages
    kwargs["stream"] = False

    for attempt in range(_MAX_RETRIES):
        try:
            resp = await complete(kwargs)
            if resp is None or not resp.choices:  # type: ignore[union-attr]
                raise ValueError("Provider returned empty response (check base_url and model name)")
            return _THINKING.sub("", resp.choices[0].message.content or "")  # type: ignore[union-attr]
        except Exception as exc:
            # Keep broad: litellm surfaces errors as its own exception hierarchy
            # which varies by provider. Narrowing here would miss valid failures.
            if is_rejection(exc) or attempt == _MAX_RETRIES - 1:
                raise
            wait = 2 ** attempt
            logger.warning("Chat attempt %d failed, retrying in %ds: %s", attempt + 1, wait, describe_error(exc))
            await asyncio.sleep(wait)
    raise RuntimeError("Unreachable")


async def chat_stream(
    messages: list[dict],
    provider_type: str,
    base_url: str,
    api_key: str,
    model: str,
    extra_headers: dict,
) -> AsyncIterator[str]:
    kwargs = make_chat_kwargs(provider_type, base_url, api_key, model, extra_headers)
    kwargs["messages"] = messages
    kwargs["stream"] = True

    try:
        resp = await complete(kwargs)
    except Exception as exc:
        logger.warning("Chat stream failed: %s", describe_error(exc))
        raise RuntimeError(f"Chat stream failed: {exc}") from exc
    if resp is None:
        raise RuntimeError("Chat stream failed: provider returned empty response (check base_url and model name)")
    # Some servers put the reasoning in the reply itself: hold the start back until it's
    # clear whether it is reasoning, and drop it if so.
    start, started = "", False
    async for chunk in resp:  # type: ignore[union-attr]
        if not chunk.choices:
            continue
        delta = chunk.choices[0].delta.content
        if not delta:
            continue
        if started:
            yield delta
            continue
        start = _THINKING.sub("", start + delta).lstrip()
        if start and not start.startswith("<think>") and not "<think>".startswith(start):
            yield start
            started = True
    if not started and start and not start.startswith("<think>"):
        yield start


class _Turns:
    """Turns at a model that runs on this computer. It answers one request at a time, so
    a chat question would wait behind every queued screenshot; chat goes first instead."""

    def __init__(self) -> None:
        self._background = asyncio.Semaphore(1)
        self._chats = 0
        self._no_chat = asyncio.Event()
        self._no_chat.set()

    @asynccontextmanager
    async def background(self):
        async with self._background:
            await self._no_chat.wait()
            yield

    @asynccontextmanager
    async def chat(self):
        self._chats += 1
        self._no_chat.clear()
        try:
            yield
        finally:
            self._chats -= 1
            if not self._chats:
                self._no_chat.set()


def make_chat_fn():
    """Return (chat_complete_fn, stream_fn) bound to current config."""
    from brn_daemon.config import get_chat_api_key, load_config
    cfg = load_config()
    cp = cfg.chat_provider
    api_key = get_chat_api_key() or ""
    turns = _Turns() if runs_locally(cp.type, cp.base_url) else None

    async def _complete(messages: list[dict]) -> str:
        async with turns.background() if turns else nullcontext():
            return await chat_complete(
                messages=messages,
                provider_type=cp.type,
                base_url=cp.base_url,
                api_key=api_key,
                model=cp.model,
                extra_headers=cp.extra_headers,
            )

    async def _stream(messages: list[dict]) -> AsyncIterator[str]:
        async with turns.chat() if turns else nullcontext():
            async for chunk in chat_stream(
                messages=messages,
                provider_type=cp.type,
                base_url=cp.base_url,
                api_key=api_key,
                model=cp.model,
                extra_headers=cp.extra_headers,
            ):
                yield chunk

    return _complete, _stream
