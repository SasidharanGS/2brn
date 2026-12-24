import asyncio
import calendar
import logging
import time
from datetime import UTC, datetime
from pathlib import Path

from brn_daemon.db import get_brn_home, get_conn, get_db_backup_path, screenshot_path

logger = logging.getLogger(__name__)

_SQLITE_MAX_VARS = 500  # stay well under SQLite's 999-variable limit

_SCREENSHOT_SUFFIXES = (".jpg", ".jpg.enc")

DB_BACKUP_MAX_AGE_SECONDS = 7 * 24 * 3600


def _batches(lst: list, size: int):
    for i in range(0, len(lst), size):
        yield lst[i : i + size]


async def purge_old_captures(months: int = 12, chroma_store=None) -> int:
    """Delete captures older than `months` months. Their screenshot files are left to
    sweep_orphaned_screenshots(), because a newer capture may use the same file.

    Returns the number of capture rows deleted.
    `chroma_store` is an optional ChromaStore instance for removing stale embeddings.
    """
    # Subtract whole calendar months (not months*30 days, which drifts ~5 days/yr).
    now = datetime.now(UTC)
    year, month = now.year, now.month - months
    while month <= 0:
        month += 12
        year -= 1
    day = min(now.day, calendar.monthrange(year, month)[1])
    cutoff = now.replace(year=year, month=month, day=day)
    cutoff_str = cutoff.strftime("%Y-%m-%dT%H:%M:%S.%f")

    async with get_conn() as conn:
        cur = await conn.execute(
            "SELECT id FROM captures WHERE captured_at < ?",
            (cutoff_str,),
        )
        ids = [row[0] for row in await cur.fetchall()]

        if not ids:
            return 0

        # Collect chroma IDs before deleting activities
        chroma_ids: list[str] = []
        if chroma_store is not None:
            for batch in _batches(ids, _SQLITE_MAX_VARS):
                placeholders = ",".join("?" * len(batch))
                cur = await conn.execute(
                    f"SELECT chroma_id FROM activities "
                    f"WHERE capture_id IN ({placeholders}) "
                    f"AND chroma_id IS NOT NULL AND chroma_id != ''",
                    batch,
                )
                chroma_ids.extend(row[0] for row in await cur.fetchall())

        # Delete in batches to respect SQLite's variable limit
        for batch in _batches(ids, _SQLITE_MAX_VARS):
            placeholders = ",".join("?" * len(batch))
            await conn.execute(
                f"DELETE FROM activities WHERE capture_id IN ({placeholders})", batch
            )
            await conn.execute(
                f"DELETE FROM captures WHERE id IN ({placeholders})", batch
            )
        await conn.commit()

    # Remove stale ChromaDB embeddings outside the SQLite transaction
    if chroma_store is not None and chroma_ids:
        try:
            chroma_store.delete_activities(chroma_ids)
            logger.info("Removed %d stale embeddings from ChromaDB", len(chroma_ids))
        except Exception:
            logger.exception("Failed to clean ChromaDB during purge")

    logger.info("Purged %d old captures (cutoff: %s)", len(ids), cutoff_str)
    return len(ids)


def _twin(p: Path) -> Path:
    """The same screenshot's other form: encrypted for a plain file, plain for an encrypted one."""
    return p.with_suffix("") if p.suffix == ".enc" else p.with_name(p.name + ".enc")


def _sweep_orphans_sync(base: Path, stored_paths: list[str], cutoff_mtime: float) -> int:
    """Walk the screenshots tree and unlink unreferenced files. Blocking; run off-loop."""
    referenced = {screenshot_path(stored) for stored in stored_paths}
    deleted = 0
    if not base.exists():
        return 0
    for p in base.rglob("*"):
        try:
            if not p.is_file():
                continue
            if not p.name.endswith(_SCREENSHOT_SUFFIXES):
                continue
            if p in referenced:
                continue
            # Encrypting or decrypting everything renames the files first and updates the
            # rows last, so until then (or if it was cut short) a row names the other form.
            if _twin(p) in referenced and not _twin(p).exists():
                continue
            if p.stat().st_mtime >= cutoff_mtime:
                continue
            p.unlink()
            deleted += 1
        except OSError:
            logger.exception("Could not sweep %s", p)
    return deleted


async def sweep_orphaned_screenshots(min_age_seconds: int = 3600) -> int:
    """Delete screenshot files not referenced by any captures row. Best-effort.

    The only place a screenshot is deleted: captures can share one, so a file goes
    when its last row has. It also cleans up files orphaned by a crash between save
    and DB insert. Only files older than ``min_age_seconds`` are touched so an
    in-flight save can never be swept.
    """
    async with get_conn() as conn:
        cur = await conn.execute(
            "SELECT file_path FROM captures WHERE file_path IS NOT NULL"
        )
        stored_paths = [row[0] for row in await cur.fetchall()]

    base = get_brn_home() / "screenshots"
    cutoff = time.time() - min_age_seconds
    loop = asyncio.get_running_loop()
    deleted = await loop.run_in_executor(None, _sweep_orphans_sync, base, stored_paths, cutoff)
    if deleted:
        logger.info("Swept %d orphaned screenshot files", deleted)
    return deleted


def delete_old_db_backup() -> None:
    """Delete the copy made before a database upgrade once it is a week old: it still
    holds captures that the retention purge has since deleted."""
    backup = get_db_backup_path()
    if backup.exists() and time.time() - backup.stat().st_mtime > DB_BACKUP_MAX_AGE_SECONDS:
        backup.unlink()
        logger.info("Deleted the week-old database backup")
