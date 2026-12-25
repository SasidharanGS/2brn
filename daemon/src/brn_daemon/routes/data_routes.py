"""Export my data / delete all my data (Settings → Data).

Every endpoint is gated to **loopback + the master token** by the auth
middleware (``main._require_api_token``): only the desktop UI can measure,
export or wipe — never a paired phone.

Export builds the zip in a private temp directory and streams it back; the
Electron main process picks where to save it, so no caller-supplied path is
ever written to.

Delete-all pauses capture, removes 2brn's keychain entries, then asks the
daemon to shut down. The data directory itself is wiped in ``main.lifespan``
once every service has stopped, and the supervisor (the Electron app or the
launchd agent) restarts the daemon into a fresh, first-run state.
"""

import asyncio
import shutil
import tempfile
from datetime import date
from pathlib import Path

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import FileResponse
from pydantic import BaseModel
from starlette.background import BackgroundTask

from brn_daemon import repository
from brn_daemon.config import delete_all_keychain_entries
from brn_daemon.context import AppContext, get_context
from brn_daemon.db import get_brn_home
from brn_daemon.shutdown import request_shutdown
from brn_daemon.user_data import build_export_zip, is_safe_to_wipe, mark_wipe_pending

router = APIRouter()

DELETE_CONFIRMATION = "DELETE"


class DeleteAllRequest(BaseModel):
    confirm: str


class StorageResponse(BaseModel):
    """Bytes used in the data folder."""

    screenshots: int
    database: int
    other: int  # backups, logs


def _measure_storage() -> StorageResponse:
    home = get_brn_home()
    used = StorageResponse(screenshots=0, database=0, other=0)
    for path in home.rglob("*"):
        try:
            size = path.stat().st_size if path.is_file() else 0
        except OSError:
            continue  # deleted meanwhile
        relative = path.relative_to(home)
        if relative.parts[0] == "screenshots":
            used.screenshots += size
        elif relative.as_posix() in ("2brn.db", "2brn.db-wal", "2brn.db-shm"):
            used.database += size
        else:
            used.other += size
    return used


@router.get("/data/storage", response_model=StorageResponse)
async def get_storage():
    return await asyncio.get_running_loop().run_in_executor(None, _measure_storage)


@router.get("/data/export")
async def export_data(screenshots: bool = False, ctx: AppContext = Depends(get_context)):
    """Zip of journals, blog posts and chats (Markdown) and activities (JSON); screenshots optional."""
    tmp_dir = Path(tempfile.mkdtemp(prefix="2brn-export-"))
    filename = f"2brn-export-{date.today().isoformat()}.zip"
    dest = tmp_dir / filename
    try:
        await build_export_zip(
            dest, include_screenshots=screenshots, screenshot_key=ctx.screenshot_key
        )
    except Exception:
        shutil.rmtree(tmp_dir, ignore_errors=True)
        raise
    return FileResponse(
        dest,
        media_type="application/zip",
        filename=filename,
        background=BackgroundTask(shutil.rmtree, tmp_dir, ignore_errors=True),
    )


@router.post("/data/delete-all")
async def delete_all_data(body: DeleteAllRequest, ctx: AppContext = Depends(get_context)):
    """Remove every 2brn keychain entry and all data under ``~/.2brn``. Irreversible."""
    if body.confirm != DELETE_CONFIRMATION:
        raise HTTPException(400, f"Type {DELETE_CONFIRMATION} to confirm")
    if not is_safe_to_wipe(get_brn_home()):
        raise HTTPException(
            409, "BRN_HOME is your home folder (or above it) — refusing to delete it"
        )

    ctx.paused = True  # stop capturing right away
    # Plugin keychain entries are named from the plugins table, so read it before the wipe.
    try:
        delete_all_keychain_entries(await repository.plugin_env_keys())
    except Exception as exc:
        raise HTTPException(500, f"Could not remove 2brn's keychain entries: {exc}") from exc

    # Recorded on disk first, so the wipe still happens if shutdown is interrupted.
    mark_wipe_pending()
    ctx.wipe_on_shutdown = True
    request_shutdown()
    return {"ok": True}
