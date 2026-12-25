"""
mcp_client.py — Hand-rolled stdlib MCP JSON-RPC client.

Why not the official `mcp` Python SDK?
- The SDK is still evolving rapidly; pinning it as a dep adds risk for a desktop tool.
- Our use case is narrow (tool-call dispatch only); the full SDK adds ~1MB of transitive deps.
- Stdlib-only means zero extra install friction for end users.
- TODO: Re-evaluate when mcp SDK reaches 1.0 stable and settles its transport API.

Protocol: MCP 2024-11-05 over stdio JSON-RPC 2.0.
Timeout: 30s per tool call.
"""

import asyncio
import json
import logging
import os
import platform
import shutil
import time
from dataclasses import dataclass, field
from typing import Any

logger = logging.getLogger(__name__)

_BASE_ENV_KEYS = {
    "PATH",
    "HOME",
    "USER",
    "LOGNAME",
    "LANG",
    "LC_ALL",
    "LC_CTYPE",
    "TMPDIR",
    "TEMP",
    "TMP",
    "TERM",
    "COLORTERM",
}
_WINDOWS_ENV_KEYS = {
    "SYSTEMROOT",
    "SYSTEMDRIVE",
    "COMSPEC",
    "USERPROFILE",
    "APPDATA",
    "LOCALAPPDATA",
}


def _build_subprocess_env(plugin_env: dict[str, str]) -> dict[str, str]:
    """Return a minimal env for an MCP subprocess.

    Whitelists only OS-level vars needed by runtimes (node, python, etc.)
    to locate binaries and temp dirs. Merges plugin_env on top.
    Never passes arbitrary daemon env vars (API keys, tokens, etc.).
    """
    allowed = _BASE_ENV_KEYS | (_WINDOWS_ENV_KEYS if platform.system() == "Windows" else set())
    base = {k: v for k, v in os.environ.items() if k in allowed}
    return {**base, **plugin_env}


async def _end_process_tree(pid: int) -> None:
    """Windows: end a process and all it started. npx.cmd runs the plugin a few processes
    down, and ending only the first one would leave the plugin running."""
    taskkill = await asyncio.create_subprocess_exec(
        "taskkill",
        "/PID",
        str(pid),
        "/T",
        "/F",
        stdout=asyncio.subprocess.DEVNULL,
        stderr=asyncio.subprocess.DEVNULL,
    )
    await taskkill.wait()


# JSON-RPC error code for "method not found" / generic invalid response.
MCP_PROTOCOL_VERSION = "2024-11-05"
DEFAULT_REQUEST_TIMEOUT = 30.0  # seconds
MAX_PLUGIN_CLIENTS = 16  # cap live plugin subprocesses; evict the LRU beyond this


class MCPError(RuntimeError):
    pass


class MCPTimeoutError(MCPError):
    """Raised when an MCP request exceeds its timeout — distinct from other errors
    so callers can record a 'timeout' status rather than a generic 'error'."""


@dataclass
class MCPTool:
    name: str
    description: str = ""
    input_schema: dict[str, Any] = field(default_factory=dict)


def _normalize_id(raw: Any) -> Any:
    """Coerce a spec-permitted string/float JSON-RPC id back to the int we issued,
    so response matching is robust to non-strict servers."""
    if isinstance(raw, str):
        try:
            return int(raw)
        except ValueError:
            return raw
    if isinstance(raw, float) and raw.is_integer():
        return int(raw)
    return raw


class MCPClient:
    """Manages a single MCP server subprocess and dispatches JSON-RPC calls.

    Not thread-safe; intended to be used from a single asyncio event loop.
    """

    def __init__(
        self,
        command: str,
        args: list[str],
        env: dict[str, str] | None = None,
        request_timeout: float = DEFAULT_REQUEST_TIMEOUT,
    ) -> None:
        self.command = command
        self.args = list(args)
        self.env = dict(env or {})
        self.request_timeout = request_timeout
        self._proc: asyncio.subprocess.Process | None = None
        self._next_id = 1
        self._pending: dict[int, asyncio.Future[Any]] = {}
        self._reader_task: asyncio.Task[None] | None = None
        self._stderr_task: asyncio.Task[None] | None = None
        self._lock = asyncio.Lock()
        self._write_lock = asyncio.Lock()
        self._initialized = False
        self._tools_cache: list[MCPTool] | None = None

    @property
    def is_running(self) -> bool:
        return self._proc is not None and self._proc.returncode is None

    async def start(self) -> None:
        """Spawn the subprocess and perform the MCP handshake."""
        if self.is_running:
            return
        full_env = _build_subprocess_env(self.env)
        try:
            self._proc = await asyncio.create_subprocess_exec(
                # On Windows, starting "npx" by name misses npx.cmd; which() finds it.
                shutil.which(self.command) or self.command,
                *self.args,
                stdin=asyncio.subprocess.PIPE,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.PIPE,
                env=full_env,
                # Allow large single-line JSON tool results (e.g. a note body).
                # The default 64 KiB StreamReader limit would raise on a longer
                # line and tear down the read loop, hanging every pending request.
                limit=16 * 1024 * 1024,
            )
        except FileNotFoundError as exc:
            raise MCPError(f"Command not found: {self.command}") from exc
        except Exception as exc:
            # Keep broad: subprocess.Popen can fail with FileNotFoundError,
            # PermissionError, or OSError depending on OS and PATH state.
            raise MCPError(f"Failed to start MCP server '{self.command}': {exc}") from exc

        self._reader_task = asyncio.create_task(self._read_loop(), name="mcp-stdout")
        self._stderr_task = asyncio.create_task(self._drain_stderr(), name="mcp-stderr")

        # MCP handshake.
        try:
            await self._request(
                "initialize",
                {
                    "protocolVersion": MCP_PROTOCOL_VERSION,
                    "capabilities": {},
                    "clientInfo": {"name": "2brn", "version": "0.1.0"},
                },
            )
            await self._notify("notifications/initialized", {})
            self._initialized = True
        except Exception:
            await self.stop()
            raise

    async def stop(self) -> None:
        if self._proc and self._proc.returncode is None:
            try:
                if platform.system() == "Windows":
                    await _end_process_tree(self._proc.pid)
                else:
                    self._proc.terminate()
                try:
                    await asyncio.wait_for(self._proc.wait(), timeout=2.0)
                except TimeoutError:
                    self._proc.kill()
                    await self._proc.wait()
            except ProcessLookupError:
                pass
        for task in (self._reader_task, self._stderr_task):
            if task and not task.done():
                task.cancel()
                try:
                    await task
                except (asyncio.CancelledError, Exception):
                    pass
        # Fail any outstanding requests.
        for fut in self._pending.values():
            if not fut.done():
                fut.set_exception(MCPError("MCP client stopped"))
        self._pending.clear()
        self._proc = None
        self._initialized = False
        self._tools_cache = None

    async def list_tools(self, force_refresh: bool = False) -> list[MCPTool]:
        if self._tools_cache is not None and not force_refresh:
            return self._tools_cache
        result = await self._request("tools/list", {})
        tools_raw = result.get("tools", []) if isinstance(result, dict) else []
        tools = [
            MCPTool(
                name=t.get("name", ""),
                description=t.get("description", ""),
                input_schema=t.get("inputSchema", {}) or {},
            )
            for t in tools_raw
            if isinstance(t, dict) and t.get("name")
        ]
        self._tools_cache = tools
        return tools

    async def call_tool(self, name: str, arguments: dict[str, Any]) -> dict[str, Any]:
        result = await self._request("tools/call", {"name": name, "arguments": arguments})
        if isinstance(result, dict) and result.get("isError"):
            content = result.get("content", [])
            text = content[0].get("text", "tool error") if content else "tool error"
            raise MCPError(f"Tool '{name}' returned error: {text}")
        return result if isinstance(result, dict) else {"result": result}

    # ---- internals --------------------------------------------------------

    async def _request(self, method: str, params: dict[str, Any]) -> Any:
        if not self.is_running:
            raise MCPError("MCP server is not running")
        async with self._lock:
            req_id = self._next_id
            self._next_id += 1
            fut: asyncio.Future[Any] = asyncio.get_running_loop().create_future()
            self._pending[req_id] = fut
        msg = {"jsonrpc": "2.0", "id": req_id, "method": method, "params": params}
        await self._write(msg)
        try:
            return await asyncio.wait_for(fut, timeout=self.request_timeout)
        except TimeoutError as exc:
            self._pending.pop(req_id, None)
            raise MCPTimeoutError(
                f"MCP request '{method}' timed out after {self.request_timeout}s"
            ) from exc

    async def _notify(self, method: str, params: dict[str, Any]) -> None:
        msg = {"jsonrpc": "2.0", "method": method, "params": params}
        await self._write(msg)

    async def _write(self, msg: dict[str, Any]) -> None:
        if not self._proc or not self._proc.stdin:
            raise MCPError("MCP stdin not available")
        data = (json.dumps(msg) + "\n").encode("utf-8")
        # Serialize writes: concurrent tool calls share one client (event
        # fan-out), and an interleaved write+drain would corrupt the framed
        # JSON-RPC stream and hang both requests.
        async with self._write_lock:
            self._proc.stdin.write(data)
            await self._proc.stdin.drain()

    async def _read_loop(self) -> None:
        assert self._proc and self._proc.stdout
        try:
            while True:
                line = await self._proc.stdout.readline()
                if not line:
                    break
                try:
                    msg = json.loads(line.decode("utf-8").strip())
                except json.JSONDecodeError:
                    logger.warning("MCP non-JSON line (%d bytes)", len(line))
                    continue
                self._dispatch(msg)
        except asyncio.CancelledError:
            raise
        except Exception:
            logger.exception("MCP read loop crashed")
        # On loop exit, fail pending requests.
        for fut in self._pending.values():
            if not fut.done():
                fut.set_exception(MCPError("MCP server stream closed"))
        self._pending.clear()

    def _dispatch(self, msg: dict[str, Any]) -> None:
        if not isinstance(msg, dict):
            return
        msg_id = _normalize_id(msg.get("id"))
        if msg_id is None:
            # Server-initiated notification — ignore for now.
            return
        fut = self._pending.pop(msg_id, None)
        if fut is None or fut.done():
            return
        if "error" in msg:
            err = msg["error"]
            fut.set_exception(MCPError(f"MCP error {err.get('code')}: {err.get('message')}"))
        else:
            fut.set_result(msg.get("result"))

    async def _drain_stderr(self) -> None:
        assert self._proc and self._proc.stderr
        try:
            # Read so the plugin never blocks on a full pipe, but not logged: a plugin can
            # print what it was sent.
            while await self._proc.stderr.readline():
                pass
        except asyncio.CancelledError:
            raise
        except Exception:
            logger.exception("MCP stderr drain crashed")


class MCPClientPool:
    """Caches MCPClient instances per plugin_id, lazy-starts on first use.

    Callers must invoke `close_all()` on shutdown.
    """

    def __init__(self) -> None:
        self._clients: dict[int, MCPClient] = {}
        self._locks: dict[int, asyncio.Lock] = {}
        self._last_used: dict[int, float] = {}
        self._guard = asyncio.Lock()  # protects the dicts only, never held across start()

    def _lock_for(self, plugin_id: int) -> asyncio.Lock:
        lock = self._locks.get(plugin_id)
        if lock is None:
            lock = asyncio.Lock()
            self._locks[plugin_id] = lock
        return lock

    async def get(
        self,
        plugin_id: int,
        command: str,
        args: list[str],
        env: dict[str, str],
    ) -> MCPClient:
        # Per-plugin lock: only concurrent gets for the SAME plugin serialize, so
        # one plugin's slow handshake doesn't block every other plugin's get().
        async with self._guard:
            lock = self._lock_for(plugin_id)
        async with lock:
            existing = self._clients.get(plugin_id)
            if existing and existing.is_running:
                self._last_used[plugin_id] = time.monotonic()
                return existing
            # Replace stale (crashed) client.
            if existing:
                await existing.stop()
            await self._maybe_evict_lru(plugin_id)
            client = MCPClient(command=command, args=args, env=env)
            await client.start()
            self._clients[plugin_id] = client
            self._last_used[plugin_id] = time.monotonic()
            return client

    async def _maybe_evict_lru(self, keep_id: int) -> None:
        """Bound live plugin subprocesses: stop the least-recently-used other
        client when at capacity (it lazily restarts on next use)."""
        if len(self._clients) < MAX_PLUGIN_CLIENTS:
            return
        candidates = [
            (t, pid)
            for pid, t in self._last_used.items()
            if pid != keep_id and pid in self._clients
        ]
        if not candidates:
            return
        _, victim = min(candidates)
        client = self._clients.pop(victim, None)
        self._last_used.pop(victim, None)
        if client:
            try:
                await client.stop()
            except Exception:
                logger.exception("Failed to stop evicted MCP client %s", victim)

    async def restart(self, plugin_id: int) -> None:
        async with self._guard:
            lock = self._lock_for(plugin_id)
        async with lock:
            client = self._clients.pop(plugin_id, None)
            self._last_used.pop(plugin_id, None)
            if client:
                await client.stop()

    async def close_all(self) -> None:
        async with self._guard:
            clients = list(self._clients.values())
            self._clients.clear()
            self._last_used.clear()
        await asyncio.gather(*(c.stop() for c in clients), return_exceptions=True)
