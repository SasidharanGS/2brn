import asyncio
import platform
import sqlite3
from importlib.metadata import PackageNotFoundError, version

import httpx2
from fastapi import APIRouter, Depends, Query
from fastapi.responses import PlainTextResponse
from pydantic import BaseModel

from brn_daemon.context import AppContext, get_context
from brn_daemon.repository import count_captures_today

router = APIRouter()


class LogsResponse(BaseModel):
    lines: list[dict]


class DebugStatusResponse(BaseModel):
    daemon: dict
    gateway: dict
    search_index: dict
    last_error: dict | None
    failed_capture_ids: list[int]


@router.get("/logs", response_model=LogsResponse)
async def get_logs(
    level: str | None = Query(default=None),
    limit: int = Query(default=100, ge=1, le=500),
):
    from brn_daemon.log_buffer import log_buffer

    return LogsResponse(lines=log_buffer.get(level=level, limit=limit))


async def _daemon_section(ctx: AppContext) -> dict:
    """Capture/inference state read from the app context."""
    _iq = ctx.inference_queue
    return {
        "status": "paused" if ctx.paused else "capturing",
        "capture_count_today": await count_captures_today(),
        "last_captured_at": ctx.last_captured_at,
        "paused": bool(ctx.paused),
        "dropped_inferences": _iq.dropped_count if _iq is not None else 0,
        "inference_queue_depth": _iq.queue_depth if _iq is not None else 0,
    }


async def _memory_counts(ctx: AppContext) -> dict:
    """Number of activity and note memories in the search index (0 if unavailable)."""
    if ctx.search_index is not None:
        try:
            return await ctx.search_index.counts()
        except sqlite3.Error:
            pass  # a damaged database is when "Copy diagnostics" is needed most
    return {"activity_memories": 0, "note_memories": 0}


@router.get("/debug/status", response_model=DebugStatusResponse)
async def get_debug_status(ctx: AppContext = Depends(get_context)):
    from brn_daemon.config import load_config

    cfg = await asyncio.get_event_loop().run_in_executor(None, load_config)

    daemon_section = await _daemon_section(ctx)
    _iq = ctx.inference_queue

    # Gateway reachability — try /actuator/health with 3s timeout
    gateway_reachable = False
    try:
        async with httpx2.AsyncClient(timeout=3.0) as client:
            base = cfg.chat_provider.base_url.rstrip("/")
            if base.endswith("/v1"):
                base = base[:-3]
            r = await client.get(f"{base}/actuator/health")
            gateway_reachable = r.status_code == 200
    except Exception:
        gateway_reachable = False

    gateway_section = {
        "url": cfg.chat_provider.base_url,
        "reachable": gateway_reachable,
        "model": cfg.chat_provider.model,
    }

    # Last error from log buffer
    from brn_daemon.log_buffer import log_buffer

    errors = log_buffer.get(level="ERROR", limit=500)
    last_error = errors[-1] if errors else None

    return DebugStatusResponse(
        daemon=daemon_section,
        gateway=gateway_section,
        search_index=await _memory_counts(ctx),
        last_error=last_error,
        failed_capture_ids=_iq.failed_capture_ids if _iq is not None else [],
    )


def _daemon_version() -> str:
    try:
        return version("brn-daemon")
    except PackageNotFoundError:
        return "unknown"


@router.get("/debug/diagnostics", response_class=PlainTextResponse)
async def get_diagnostics(ctx: AppContext = Depends(get_context)) -> str:
    """Redacted plain-text diagnostics for a bug report (see brn_daemon.diagnostics).

    Built only on request, returned only to the local app; nothing is sent anywhere.
    Unlike /debug/status it makes no network calls (no provider reachability probe).
    """
    from brn_daemon.config import load_config
    from brn_daemon.diagnostics import build_report, provider_location
    from brn_daemon.log_buffer import log_buffer

    cfg = await asyncio.get_event_loop().run_in_executor(None, load_config)
    _iq = ctx.inference_queue
    status = {
        **await _daemon_section(ctx),
        **await _memory_counts(ctx),
        "daemon_version": _daemon_version(),
        "python_version": platform.python_version(),
        "failed_captures": len(_iq.failed_capture_ids) if _iq is not None else 0,
        "capture_interval_seconds": cfg.capture_interval_seconds,
        "chat_provider_type": cfg.chat_provider.type,
        "chat_model": cfg.chat_provider.model,
        "chat_provider_location": provider_location(cfg.chat_provider.base_url),
        "lan_access": cfg.lan_access,
        "joplin_enabled": cfg.joplin_enabled,
    }
    return build_report(status, log_buffer.get(limit=100))
