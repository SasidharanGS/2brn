import asyncio
import json
import logging
import re
from collections.abc import AsyncGenerator
from contextlib import aclosing, asynccontextmanager, nullcontext
from typing import Any
from urllib.parse import urlsplit
from urllib.request import getproxies, proxy_bypass

import httpx2
import openai

from brn_daemon.config import get_chat_api_key, load_config

logger = logging.getLogger(__name__)

_MAX_RETRIES = 3

OLLAMA_PORT = 11434
# Asked for on every call. Ollama's own default can be 4096 on a computer with less memory,
# and it silently cuts what doesn't fit; a busy day's chat or journal needs about 11,000.
OLLAMA_CONTEXT_TOKENS = 16384

# The longest wait for a provider to send something. Five minutes lets a slow local model
# write a long journal.
CHAT_TIMEOUT_SECONDS = 300
CHECK_TIMEOUT_SECONDS = 60

# Each provider's OpenAI-compatible API (Ollama: its own), used when the user gives no
# address. The two missing types have none: `azure` and `openai_compatible`.
_DEFAULT_URLS = {
    "openai": "https://api.openai.com/v1",
    "anthropic": "https://api.anthropic.com/v1",
    "ollama": f"http://localhost:{OLLAMA_PORT}",
    "groq": "https://api.groq.com/openai/v1",
    "together": "https://api.together.ai/v1",
    "cohere": "https://api.cohere.ai/compatibility/v1",
}
# Up to 0.2.0 these two were set up with only the host in the address.
_API_PATHS = {"azure": "/openai/v1", "anthropic": "/v1"}
_THIS_COMPUTER = ("localhost", "127.0.0.1", "::1")


class ProviderNotSetUp(Exception):
    """The settings lack something, so nothing was sent."""


def api_url(provider_type: str, base_url: str) -> str:
    """Where to send requests: the user's address if there is one."""
    url = base_url.rstrip("/")
    if _is_ollama(provider_type, base_url):
        # Its own API, not the OpenAI-style one, which can't set the context size.
        url = url.removesuffix("/v1")
        provider_type = "ollama"
    if not url:
        return _DEFAULT_URLS.get(provider_type, "")
    if not urlsplit(url).path:
        url += _API_PATHS.get(provider_type, "")
    return url


def _is_ollama(provider_type: str, base_url: str) -> bool:
    """Ollama, also when it was set up by its OpenAI-style address (as the setup wizard
    did up to 0.2.0)."""
    return provider_type == "ollama" or (
        provider_type == "openai_compatible"
        and re.search(rf":{OLLAMA_PORT}(/|$)", base_url) is not None
    )


def runs_locally(provider_type: str, base_url: str) -> bool:
    """Whether the model runs on this computer (or is Ollama elsewhere), where one request
    at a time is all it can do."""
    return _is_ollama(provider_type, base_url) or urlsplit(base_url).hostname in _THIS_COMPUTER


def _proxy(url: str) -> str | None:
    """The system's proxy for this address. Not left to httpx2, which ignores the system's
    list of exceptions and fails if any proxy is a SOCKS one, even one it wouldn't use."""
    parts = urlsplit(url)
    if not parts.hostname or parts.hostname in _THIS_COMPUTER or proxy_bypass(parts.hostname):
        return None
    proxies = getproxies()
    proxy = proxies.get(parts.scheme) or proxies.get("all")
    return f"http://{proxy}" if proxy and "://" not in proxy else proxy


def _http_client(url: str, timeout: float) -> httpx2.AsyncClient:
    """Made for each call, so a proxy that is set or removed later counts too."""
    return openai.DefaultAsyncHttpx2Client(
        timeout=timeout,
        proxy=_proxy(url),
        trust_env=False,
        verify=httpx2.create_ssl_context(),  # still follows SSL_CERT_FILE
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


def error_text(exc: Exception) -> str:
    """A failed AI call for the user: the provider's own message, if it sent one."""
    body = getattr(exc, "body", None)  # openai's errors
    return str(isinstance(body, dict) and body.get("message") or exc)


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


class ChatClient:
    """The user's AI model. One is created at start-up and shared, so reload() moves every
    feature to a changed provider at once."""

    def __init__(self) -> None:
        # (address, model) of OpenAI-compatible providers that refused `reasoning_effort: none`.
        self._keeps_reasoning: set[tuple[str, str]] = set()
        self.reload()

    def reload(self) -> None:
        """Use the provider saved in the settings."""
        cp = load_config().chat_provider
        self._type = cp.type
        self._url = api_url(cp.type, cp.base_url)
        self._api_key = get_chat_api_key() or ""
        self._model = cp.model
        self._extra_headers = cp.extra_headers
        self._speaks_ollama = _is_ollama(cp.type, cp.base_url)
        self._turns = _Turns() if runs_locally(cp.type, cp.base_url) else None

    async def complete(self, messages: list[dict]) -> str:
        """The whole reply. A failure is tried again, a refusal isn't."""
        async with self._turns.background() if self._turns else nullcontext():
            for attempt in range(_MAX_RETRIES):
                try:
                    return await self._reply(messages, CHAT_TIMEOUT_SECONDS)
                except Exception as exc:
                    if (
                        is_rejection(exc)
                        or isinstance(exc, ProviderNotSetUp)
                        or attempt == _MAX_RETRIES - 1
                    ):
                        raise
                    wait = 2**attempt
                    logger.warning(
                        "Chat attempt %d failed, retrying in %ds: %s",
                        attempt + 1,
                        wait,
                        describe_error(exc),
                    )
                    await asyncio.sleep(wait)
        raise RuntimeError("Unreachable")

    async def stream(self, messages: list[dict]) -> AsyncGenerator[str, None]:
        """The reply as it's written. Closing the iterator closes the connection, which
        stops a local model from writing the rest."""
        async with self._turns.chat() if self._turns else nullcontext():
            # Some servers put the reasoning in the reply itself: hold the start back until
            # it's clear whether it is reasoning, and drop it if so.
            start, started = "", False
            try:
                async with aclosing(self._deltas(messages)) as deltas:
                    async for delta in deltas:
                        if not delta:
                            continue
                        if started:
                            yield delta
                            continue
                        start = _THINKING.sub("", start + delta).lstrip()
                        if (
                            start
                            and not start.startswith("<think>")
                            and not "<think>".startswith(start)
                        ):
                            yield start
                            started = True
            except Exception as exc:
                logger.warning("Chat stream failed: %s", describe_error(exc))
                raise RuntimeError(f"Chat stream failed: {error_text(exc)}") from exc
            if not started and start and not start.startswith("<think>"):
                yield start

    async def check(self) -> None:
        """One tiny request, to see whether the provider answers. Raises if it doesn't."""
        await self._reply(
            [{"role": "user", "content": "Reply with the word OK."}], CHECK_TIMEOUT_SECONDS
        )

    async def _reply(self, messages: list[dict], timeout: float) -> str:
        self._require_setup()
        async with _http_client(self._url, timeout) as http:
            if self._speaks_ollama:
                text = "".join([d async for d in self._ollama(http, messages, stream=False)])
            else:
                resp = await self._create(http, messages, stream=False, max_retries=0)
                if not getattr(resp, "choices", None):  # a web page arrives as a str
                    raise ValueError(
                        "Provider returned empty response (check base_url and model name)"
                    )
                text = resp.choices[0].message.content or ""
        return _THINKING.sub("", text)

    async def _deltas(self, messages: list[dict]) -> AsyncGenerator[str, None]:
        self._require_setup()
        async with _http_client(self._url, CHAT_TIMEOUT_SECONDS) as http:
            if self._speaks_ollama:
                async with aclosing(self._ollama(http, messages, stream=True)) as deltas:
                    async for delta in deltas:
                        yield delta
                return
            # Nothing above tries a chat again, so the SDK does, until the reply starts.
            async with await self._create(
                http,
                messages,
                stream=True,
                max_retries=openai.DEFAULT_MAX_RETRIES,
            ) as chunks:
                async for chunk in chunks:
                    # Azure's content filter sends chunks with a choice but no delta.
                    if chunk.choices and chunk.choices[0].delta:
                        yield chunk.choices[0].delta.content or ""

    def _require_setup(self) -> None:
        if not self._model:
            raise ProviderNotSetUp("No chat model is set up yet.")
        if not self._url:
            raise ProviderNotSetUp(
                "This provider needs an address. Enter its Base URL in Settings."
            )

    async def _create(
        self, http: httpx2.AsyncClient, messages: list[dict], *, stream: bool, max_retries: int
    ) -> Any:
        """One call through the openai SDK. If the provider refuses to be told not to
        reason, ask again without that, and don't tell it again."""
        client = openai.AsyncOpenAI(
            base_url=self._url,
            api_key=self._api_key or "no-key",
            default_headers=self._extra_headers,
            timeout=http.timeout,
            max_retries=max_retries,
            http_client=http,
        )
        request: dict[str, Any] = {"model": self._model, "messages": messages, "stream": stream}
        route = (self._url, self._model)
        if self._type == "openai_compatible" and route not in self._keeps_reasoning:
            try:
                return await client.chat.completions.create(**request, reasoning_effort="none")
            except Exception as exc:
                if not is_rejection(exc):
                    raise
            resp = await client.chat.completions.create(**request)
            self._keeps_reasoning.add(route)
            return resp
        return await client.chat.completions.create(**request)

    async def _ollama(
        self, http: httpx2.AsyncClient, messages: list[dict], *, stream: bool
    ) -> AsyncGenerator[str, None]:
        """One call to Ollama's /api/chat: a line of JSON per piece of the reply, or a
        single one when not streaming."""
        auth = {"Authorization": f"Bearer {self._api_key}"} if self._api_key else {}
        body = {
            "model": self._model,
            "messages": messages,
            "stream": stream,
            "think": False,
            "options": {"num_ctx": OLLAMA_CONTEXT_TOKENS},
        }
        async with http.stream(
            "POST",
            f"{self._url}/api/chat",
            json=body,
            headers=auth | self._extra_headers,
        ) as resp:
            if resp.is_error:
                await resp.aread()
                raise openai.APIStatusError(resp.text, response=resp, body=None)
            async for line in resp.aiter_lines():
                event = json.loads(line)
                if "error" in event:  # too late for a status code
                    raise openai.APIError(event["error"], resp.request, body=None)
                yield event["message"]["content"]
                if event["done"]:
                    return
            raise openai.APIError(
                "Ollama stopped before the reply was finished", resp.request, body=None
            )
