import asyncio
import os
import signal


def request_shutdown() -> None:
    """SIGTERM ourselves shortly after the response is sent (uvicorn shuts down gracefully)."""
    asyncio.get_running_loop().call_later(0.5, os.kill, os.getpid(), signal.SIGTERM)
