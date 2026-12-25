"""Stopping the daemon from inside it, cleanly and the same way on every OS."""

import asyncio
import sys
from collections.abc import AsyncGenerator
from contextlib import aclosing

import uvicorn

# Tells the desktop app why the daemon didn't start, so it can tell the user instead of
# retrying (NEWER_DATABASE_EXIT_CODE in ui/electron/daemon.ts).
NEWER_DATABASE_EXIT_CODE = 78

# The server running this daemon, set by serve(). ``python -m brn_daemon.main`` is the
# daemon's only entry point (the desktop app, the LaunchAgent and the docs all use it).
_server: uvicorn.Server | None = None
_exit_code = 1
_ending: set[asyncio.Task] = set()  # the tasks inside end_on_shutdown()


class _Server(uvicorn.Server):
    async def shutdown(self, sockets=None) -> None:
        for task in tuple(_ending):
            task.cancel()
        await super().shutdown(sockets)


async def end_on_shutdown(stream: AsyncGenerator[str, None]) -> AsyncGenerator[str, None]:
    """A streamed response that ends when the daemon stops. uvicorn waits for open
    responses, and a chat reply can take minutes: quitting the app would hang."""
    task = asyncio.current_task()
    assert task is not None
    _ending.add(task)
    try:
        async with aclosing(stream):
            async for piece in stream:
                yield piece
    finally:
        _ending.discard(task)


def serve(config: uvicorn.Config) -> None:
    """Run the daemon's HTTP server until request_shutdown() or a signal stops it."""
    global _server
    _server = _Server(config)
    try:
        _server.run()
    except SystemExit:
        if _server.started:
            raise
        sys.exit(_exit_code)  # not uvicorn's own code, which doesn't say why


def set_exit_code(code: int) -> None:
    """The process's exit code if start-up fails (uvicorn hides why it did)."""
    global _exit_code
    _exit_code = code


def request_shutdown() -> None:
    """Stop the daemon shortly after the current response is sent.

    uvicorn then exits gracefully: it stops accepting connections, lets open requests
    finish and runs the lifespan shutdown (which "Delete all my data" relies on).
    Signalling ourselves would do the same on macOS and Linux, but on Windows
    os.kill(pid, SIGTERM) ends the process at once, so the server is told directly.
    """
    server = _server
    if server is None:
        raise RuntimeError("the daemon wasn't started through brn_daemon.shutdown.serve()")
    asyncio.get_running_loop().call_later(0.5, setattr, server, "should_exit", True)
