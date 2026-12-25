import os
from importlib.metadata import version

from fastapi import APIRouter, Depends
from pydantic import BaseModel

from brn_daemon.context import AppContext, get_context
from brn_daemon.encryption import is_locked
from brn_daemon.repository import count_captures_today
from brn_daemon.shutdown import request_shutdown

router = APIRouter()

DAEMON_VERSION = version("brn-daemon")

# Set by the desktop app on the daemon it starts. A daemon that reports it but that the
# running app didn't start was left behind by an earlier launch (a crash or force-quit),
# so the app replaces it rather than using it: see ui/electron/main.ts.
MANAGED_BY_APP = os.environ.get("BRN_MANAGED_BY_APP") == "1"


class StatusResponse(BaseModel):
    # "capturing" | "paused" | "locked" (screenshot password needed) | "error"
    # | "unavailable" (excluded apps can't be checked, or on Wayland the screen can't be
    # read yet: see unavailable_reason)
    status: str
    # While status is "unavailable": "wayland" | "gnome_extension" | "no_window_list"
    # | "screen_unreadable" | "screencast_pending" | "screencast_cancelled" | "screencast_stopped"
    # | "screencast_unavailable" (see capture.CaptureUnavailable)
    unavailable_reason: str | None
    capture_count_today: int
    # Captures the model hasn't described yet
    unclassified_count: int
    last_captured_at: str | None
    daemon_version: str
    managed_by_app: bool


@router.get("/status", response_model=StatusResponse)
async def get_status(ctx: AppContext = Depends(get_context)):
    status = (
        "locked"
        if is_locked(ctx.screenshot_key)
        else "paused"
        if ctx.paused
        else "unavailable"
        if ctx.capture_unavailable
        else "capturing"
    )
    return StatusResponse(
        status=status,
        unavailable_reason=ctx.capture_unavailable if status == "unavailable" else None,
        capture_count_today=await count_captures_today(),
        unclassified_count=ctx.inference_queue.unclassified_count if ctx.inference_queue else 0,
        last_captured_at=ctx.last_captured_at,
        daemon_version=DAEMON_VERSION,
        managed_by_app=MANAGED_BY_APP,
    )


@router.post("/shutdown")
async def shutdown():
    """Stop the daemon. Desktop only (the master token on this computer)."""
    request_shutdown()
    return {"ok": True}
