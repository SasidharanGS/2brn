import asyncio
import json
import logging
from dataclasses import dataclass

import aiosqlite
import keyring
import pytest
from keyring.backend import KeyringBackend
from keyring.errors import PasswordDeleteError

from brn_daemon.config import Config, ProviderConfig, save_config
from brn_daemon.db import get_db_path, init_db


class MemoryKeyring(KeyringBackend):
    """A secret store that lives in memory, so tests behave the same on every OS
    and never touch the real keychain."""

    priority = 1  # type: ignore[assignment]

    def __init__(self):
        super().__init__()
        self.store: dict[tuple[str, str], str] = {}

    def get_password(self, service, username):
        return self.store.get((service, username))

    def set_password(self, service, username, password):
        self.store[(service, username)] = password

    def delete_password(self, service, username):
        if self.store.pop((service, username), None) is None:
            raise PasswordDeleteError(username)


@pytest.fixture(autouse=True)
def memory_keyring():
    previous = keyring.get_keyring()
    backend = MemoryKeyring()
    keyring.set_keyring(backend)
    yield backend
    keyring.set_keyring(previous)


@pytest.fixture
def tmp_home(tmp_path, monkeypatch):
    monkeypatch.setenv("BRN_HOME", str(tmp_path))
    root = logging.getLogger()
    handlers = root.handlers[:]
    yield tmp_path
    # A test that starts the daemon's lifespan leaves its log file open.
    for handler in set(root.handlers) - set(handlers):
        handler.close()
    root.handlers[:] = handlers


class FakeSearchModel:
    """Stands in for the built-in search model: every text gets the vector set for it in
    `vectors`, or else `default`."""

    def __init__(self):
        self.vectors: dict[str, list[float]] = {}
        self.default = [1.0, 0.0]
        self.embedded: list[str] = []
        self.fail_after: int | None = None  # this many texts work, then it breaks
        self.while_embedding = None  # what else happens meanwhile

    async def embed_batch(self, texts):
        if self.while_embedding:
            await self.while_embedding()
        if self.fail_after is not None and len(self.embedded) >= self.fail_after:
            raise RuntimeError("no memory left")
        self.embedded += texts
        return [self.vectors.get(text, self.default) for text in texts]

    async def embed(self, text):
        return (await self.embed_batch([text]))[0]

    async def embed_query(self, question):
        return self.vectors.get(question, self.default)


@pytest.fixture
def search_model():
    return FakeSearchModel()


@pytest.fixture
async def db(tmp_home):
    await init_db()
    path = get_db_path()
    async with aiosqlite.connect(path) as conn:
        await conn.execute("PRAGMA foreign_keys = ON")
        yield conn


@dataclass
class Reply:
    """What the stub provider does with a request."""

    pieces: tuple[str, ...] = ("ok",)
    status: int = 200
    error: str = ""  # with a status below 400: sent after the pieces
    hangs: bool = False  # goes quiet after the pieces, until the client leaves
    cut_off: bool = False  # closes the connection after the pieces


class StubProvider:
    """An AI provider on this computer that speaks both protocols 2brn uses: the
    OpenAI-style API under /v1, and Ollama's own under /api."""

    def __init__(self):
        self.replies = [Reply()]  # one per request; the last one is repeated
        self.requests: list[dict] = []  # path, headers and body of each
        self.client_left = asyncio.Event()  # set when a hanging request is dropped

    async def serve(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        try:
            head = (await reader.readuntil(b"\r\n\r\n")).decode().splitlines()
            headers = {k.lower(): v for k, v in (line.split(": ", 1) for line in head[1:] if line)}
            body = json.loads(await reader.readexactly(int(headers["content-length"])))
            path = head[0].split()[1]
            self.requests.append({"path": path, "headers": headers, "body": body})
            reply = self.replies.pop(0) if len(self.replies) > 1 else self.replies[0]
            ollama = path == "/api/chat"
            if reply.status >= 400:
                error = reply.error if ollama else {"message": reply.error}
                self._head(writer, reply.status, "application/json")
                writer.write(json.dumps({"error": error}).encode())
            elif body["stream"]:
                await self._stream(writer, reply, ollama)
            elif not reply.hangs:
                message = {"role": "assistant", "content": "".join(reply.pieces)}
                self._head(writer, 200, "application/json")
                writer.write(
                    json.dumps(
                        {"message": message, "done": True}
                        if ollama
                        else {"choices": [{"index": 0, "message": message}]}
                    ).encode()
                )
            await writer.drain()
            if reply.hangs:
                await reader.read()  # returns when the client closes the connection
                self.client_left.set()
        except ConnectionError:
            self.client_left.set()
        finally:
            writer.close()

    @staticmethod
    def _head(writer, status: int, content_type: str) -> None:
        # retry-after-ms: the openai SDK's own retries wait this long.
        writer.write(
            f"HTTP/1.1 {status} X\r\ncontent-type: {content_type}\r\n"
            "retry-after-ms: 1\r\nconnection: close\r\n\r\n".encode()
        )

    async def _stream(self, writer, reply: Reply, ollama: bool) -> None:
        def send(event: dict) -> None:
            line = json.dumps(event)
            writer.write((f"{line}\n" if ollama else f"data: {line}\n\n").encode())

        self._head(writer, 200, "application/x-ndjson" if ollama else "text/event-stream")
        if not ollama:
            send({"choices": [{"index": 0}]})  # as Azure's content filter
        for piece in reply.pieces:
            send(
                {"message": {"content": piece}, "done": False}
                if ollama
                else {"choices": [{"index": 0, "delta": {"content": piece}}]}
            )
            await writer.drain()
        if reply.error:
            send({"error": reply.error if ollama else {"message": reply.error}})
        elif not reply.hangs and not reply.cut_off:
            if ollama:
                send({"message": {"content": ""}, "done": True})
            else:
                send({"choices": []})  # as Azure's first and OpenAI's usage chunks
                writer.write(b"data: [DONE]\n\n")

    def configure(self, provider_type: str, **config) -> None:
        """Save this server as the provider in the settings."""
        url = self.url if provider_type == "ollama" else f"{self.url}/v1"
        save_config(
            Config(
                chat_provider=ProviderConfig(
                    **{"type": provider_type, "base_url": url, "model": "m"} | config
                )
            )
        )


@pytest.fixture
async def provider(tmp_home):
    stub = StubProvider()
    server = await asyncio.start_server(stub.serve, "127.0.0.1", 0)
    stub.url = f"http://127.0.0.1:{server.sockets[0].getsockname()[1]}"
    yield stub
    server.close()
