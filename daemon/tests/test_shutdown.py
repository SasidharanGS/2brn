"""request_shutdown stops the server cleanly, running the lifespan shutdown, on every OS
(on Windows, signalling the process would end it without running any of that)."""

import asyncio
import socket
import subprocess
import sys
import textwrap
import time
import urllib.request
from types import SimpleNamespace

import pytest
import uvicorn

from brn_daemon import main, shutdown
from brn_daemon.db import NewerDatabaseError


async def test_request_shutdown_tells_the_server_to_exit_after_the_response(monkeypatch):
    server = SimpleNamespace(should_exit=False)
    monkeypatch.setattr(shutdown, "_server", server)
    shutdown.request_shutdown()
    assert server.should_exit is False  # the response goes out first
    await asyncio.sleep(0.6)
    assert server.should_exit is True


async def test_request_shutdown_without_a_server_fails_loudly(monkeypatch):
    monkeypatch.setattr(shutdown, "_server", None)
    with pytest.raises(RuntimeError):
        shutdown.request_shutdown()


SERVER = textwrap.dedent("""
    import asyncio
    import sys
    from contextlib import asynccontextmanager
    from pathlib import Path

    import uvicorn
    from fastapi import FastAPI
    from fastapi.responses import StreamingResponse

    from brn_daemon.shutdown import end_on_shutdown, request_shutdown, serve

    port, marker = int(sys.argv[1]), Path(sys.argv[2])

    @asynccontextmanager
    async def lifespan(app):
        yield
        marker.write_text("shutdown ran")

    app = FastAPI(lifespan=lifespan)

    @app.post("/shutdown")
    async def stop():
        request_shutdown()
        return {"ok": True}

    async def endless():
        yield "one piece"
        try:
            await asyncio.Event().wait()
        except asyncio.CancelledError:  # what the chat route does
            return

    @app.get("/stream")
    async def stream():
        return StreamingResponse(end_on_shutdown(endless()))

    serve(uvicorn.Config(app, host="127.0.0.1", port=port, log_level="warning"))
""")


def _free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


@pytest.fixture
def real_server(tmp_path):
    """``(url, process, marker)`` of a running server; its shutdown code writes the marker."""
    port, marker = _free_port(), tmp_path / "marker"
    proc = subprocess.Popen(
        [sys.executable, "-c", SERVER, str(port), str(marker)], stderr=subprocess.PIPE, text=True
    )
    try:
        deadline = time.monotonic() + 30
        while True:
            try:
                socket.create_connection(("127.0.0.1", port), timeout=2).close()
                break
            except OSError:
                if proc.poll() is not None or time.monotonic() > deadline:
                    raise
                time.sleep(0.2)
        yield f"http://127.0.0.1:{port}", proc, marker
    finally:
        if proc.poll() is None:
            proc.kill()
        proc.communicate()


def _post_shutdown(url: str) -> None:
    request = urllib.request.Request(f"{url}/shutdown", method="POST")
    with urllib.request.urlopen(request, timeout=5) as response:
        assert response.status == 200


def test_real_server_runs_its_shutdown_code_and_exits_cleanly(real_server):
    url, proc, marker = real_server
    _post_shutdown(url)
    assert proc.wait(timeout=20) == 0
    assert marker.read_text() == "shutdown ran"


def test_a_reply_still_streaming_doesnt_hold_up_the_shutdown(real_server):
    """The app's window stays open, and so keeps reading the reply, until the daemon has gone."""
    url, proc, marker = real_server
    with urllib.request.urlopen(f"{url}/stream", timeout=20) as reply:
        assert reply.read(9) == b"one piece"
        _post_shutdown(url)
        assert reply.read() == b""  # ended, not broken off
        assert proc.wait(timeout=20) == 0
    assert marker.read_text() == "shutdown ran"
    assert "Traceback" not in proc.stderr.read()


def test_a_newer_database_ends_the_daemon_with_its_own_exit_code(tmp_home, monkeypatch):
    """The desktop app only sees the exit code, and tells the user to update."""

    async def refuse():
        raise NewerDatabaseError("update 2brn")

    monkeypatch.setattr(main, "init_db", refuse)
    monkeypatch.setattr(shutdown, "_server", None)
    monkeypatch.setattr(shutdown, "_exit_code", 1)
    with pytest.raises(SystemExit) as stopped:
        shutdown.serve(uvicorn.Config(main.create_app(), port=0, log_config=None))
    assert stopped.value.code == shutdown.NEWER_DATABASE_EXIT_CODE
