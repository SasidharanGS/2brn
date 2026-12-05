"""Stopping the daemon from inside it, cleanly and the same way on every OS."""
import asyncio

import uvicorn

# The server running this daemon, set by serve(). ``python -m brn_daemon.main`` is the
# daemon's only entry point (the desktop app, the LaunchAgent and the docs all use it).
_server: uvicorn.Server | None = None


def serve(config: uvicorn.Config) -> None:
    """Run the daemon's HTTP server until request_shutdown() or a signal stops it."""
    global _server
    _server = uvicorn.Server(config)
    _server.run()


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
