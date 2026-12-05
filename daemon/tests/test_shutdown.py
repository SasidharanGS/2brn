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

from brn_daemon import shutdown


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
    import sys
    from contextlib import asynccontextmanager
    from pathlib import Path

    import uvicorn
    from fastapi import FastAPI

    from brn_daemon.shutdown import request_shutdown, serve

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

    serve(uvicorn.Config(app, host="127.0.0.1", port=port, log_level="warning"))
""")


def _free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def test_real_server_runs_its_shutdown_code_and_exits_cleanly(tmp_path):
    port, marker = _free_port(), tmp_path / "marker"
    proc = subprocess.Popen([sys.executable, "-c", SERVER, str(port), str(marker)])
    try:
        deadline = time.monotonic() + 30
        while True:
            try:
                request = urllib.request.Request(f"http://127.0.0.1:{port}/shutdown", method="POST")
                with urllib.request.urlopen(request, timeout=2) as response:
                    assert response.status == 200
                break
            except OSError:
                if proc.poll() is not None or time.monotonic() > deadline:
                    raise
                time.sleep(0.2)
        assert proc.wait(timeout=20) == 0
    finally:
        if proc.poll() is None:
            proc.kill()
    assert marker.read_text() == "shutdown ran"
