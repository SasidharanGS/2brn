import asyncio
import json
import logging
import os as _os
import secrets
import time
from contextlib import asynccontextmanager
from datetime import UTC, datetime, timedelta
from datetime import date as dt_date
from logging.handlers import RotatingFileHandler
from pathlib import Path

from dotenv import load_dotenv

load_dotenv(Path(__file__).resolve().parents[2] / ".env")  # daemon/.env

import uvicorn
from apscheduler.schedulers.asyncio import AsyncIOScheduler
from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from starlette.middleware.base import BaseHTTPMiddleware

from brn_daemon.auth import PUBLIC_PATHS, device_may_call, load_or_create_token
from brn_daemon.blog import BlogGenerator
from brn_daemon.capture import (
    CaptureUnavailable,
    capture_all_monitors_with_rects,
    get_app_for_monitor,
    get_windows_snapshot,
    monitor_names,
    start_wayland_capture,
    stop_wayland_capture,
    windows_on_monitor,
)
from brn_daemon.capture_pipeline import CaptureRecorder
from brn_daemon.capture_policy import CapturePolicy, Frame, is_own_window, shows_private_window
from brn_daemon.chat import ChatService
from brn_daemon.config import (
    blog_cron_kwargs,
    get_screenshot_password,
    is_blog_day,
    load_config,
)
from brn_daemon.content_generator import is_entry_missing
from brn_daemon.context import AppContext
from brn_daemon.db import NewerDatabaseError, ensure_brn_home, get_conn, get_db_path, init_db
from brn_daemon.dedup import compute_phash
from brn_daemon.embeddings import ChromaStore, EmbeddingService
from brn_daemon.encryption import is_locked, load_encryption_state, verify_password
from brn_daemon.inference import InferenceQueue
from brn_daemon.journal import JournalGenerator
from brn_daemon.llm import ChatClient, describe_error, is_rejection
from brn_daemon.plugins import EventBus, EventNames, PluginOrchestrator
from brn_daemon.purge import delete_old_db_backup, purge_old_captures, sweep_orphaned_screenshots
from brn_daemon.repository import device_id_for_token, plugin_env_keys, touch_device
from brn_daemon.search_model import SearchModel
from brn_daemon.shutdown import NEWER_DATABASE_EXIT_CODE, set_exit_code
from brn_daemon.user_data import finish_pending_wipe, wipe_brn_home


class JsonFormatter(logging.Formatter):
    def format(self, record: logging.LogRecord) -> str:
        obj: dict = {
            "ts": datetime.now(UTC).isoformat(),
            "level": record.levelname,
            "logger": record.name,
            "msg": record.getMessage(),
        }
        if record.exc_info:
            obj["exc"] = self.formatException(record.exc_info)
        return json.dumps(obj)


_stderr_handler = logging.StreamHandler()


def _configure_logging() -> None:
    if _os.environ.get("BRN_LOG_JSON") == "1":
        _stderr_handler.setFormatter(JsonFormatter())
    else:
        _stderr_handler.setFormatter(logging.Formatter(
            "%(asctime)s %(levelname)-8s %(name)s — %(message)s",
            datefmt="%Y-%m-%d %H:%M:%S",
        ))
    logging.basicConfig(level=logging.INFO, handlers=[_stderr_handler], force=True)
    # RapidOCR writes to stderr through a handler of its own, which would miss the log file.
    rapidocr = logging.getLogger("RapidOCR")
    rapidocr.handlers.clear()
    rapidocr.propagate = True


def _open_log_file() -> RotatingFileHandler:
    """Log to ~/.2brn/daemon.log (20 MB at most, with its three older files) instead of
    stderr, whose size nothing limits. Until then, start-up errors go to stderr."""
    path = ensure_brn_home() / "daemon.log"
    log_file = RotatingFileHandler(path, maxBytes=5_000_000, backupCount=3, encoding="utf-8")
    log_file.setFormatter(_stderr_handler.formatter)
    logger.info("Logging to %s", path)
    root = logging.getLogger()
    root.addHandler(log_file)
    root.removeHandler(_stderr_handler)
    return log_file


def _close_log_file(log_file: RotatingFileHandler) -> None:
    root = logging.getLogger()
    root.addHandler(_stderr_handler)
    root.removeHandler(log_file)
    log_file.close()


_configure_logging()
logger = logging.getLogger(__name__)

# Wire log buffer into root logger so all modules' logs are captured
from brn_daemon.log_buffer import LogBufferHandler as _LogBufferHandler
from brn_daemon.log_buffer import log_buffer as _log_buffer

_root_logger = logging.getLogger()
if not any(isinstance(h, _LogBufferHandler) for h in _root_logger.handlers):
    _root_logger.addHandler(_LogBufferHandler(_log_buffer))

def _load_screenshot_key() -> bytes | None:
    """Derive the screenshot encryption key from the keychain password.

    Returns ``None`` when encryption is disabled (no password set) or when verification fails
    (wrong/corrupted password). A failure is logged but does not crash the daemon: capture
    stops (``encryption.is_locked``) until the password is entered in Settings.
    """
    state = load_encryption_state()
    if state is None:
        return None
    password = get_screenshot_password()
    if not password:
        logger.warning("Screenshot encryption is on but no password is in the keychain — capture is stopped until it's entered in Settings")
        return None
    key = verify_password(password, state)
    if key is None:
        logger.error("Screenshot password in the keychain doesn't match — capture is stopped until it's entered in Settings")
        return None
    logger.info("Screenshot encryption: enabled")
    return key


@asynccontextmanager
async def lifespan(app: FastAPI):
    ctx: AppContext = app.state.context
    finish_pending_wipe()
    log_file = _open_log_file()
    try:
        await init_db()
    except NewerDatabaseError:
        set_exit_code(NEWER_DATABASE_EXIT_CODE)
        raise

    # Migrate plugin secrets from legacy "2brn" keychain service to "2brn-plugins"
    from brn_daemon.config import migrate_plugin_keychain_entries as _migrate_keychain
    _entries_to_migrate = await plugin_env_keys()
    if _entries_to_migrate:
        _migrate_keychain(_entries_to_migrate)
        logger.info("Migrated %d plugin keychain entries to 2brn-plugins", len(_entries_to_migrate))

    cfg = load_config()
    ctx.paused = cfg.paused
    ctx.screenshot_key = _load_screenshot_key()
    ctx.api_token = load_or_create_token()
    if ctx.api_token:
        logger.info("Local API authentication: enabled")
    elif _serving_lan():
        # Never serve the network without authentication.
        raise RuntimeError("Phone access is on, but the API token file couldn't be created; refusing to start")
    else:
        logger.warning("Local API authentication: DISABLED (could not create token file)")

    chat_client = ChatClient()
    ctx.chat_client = chat_client
    embed_client = SearchModel()
    ctx.embed_client = embed_client
    chroma = ChromaStore()
    embedding_service = EmbeddingService(embed_client=embed_client, chroma_store=chroma)
    ctx.chroma_store = chroma

    event_bus = EventBus()
    ctx.event_bus = event_bus

    inference_queue = InferenceQueue(
        chat_fn=chat_client.complete,
        db_path_fn=get_db_path,
        embedding_service=embedding_service,
        event_bus=event_bus,
    )
    ctx.inference_queue = inference_queue
    journal_gen = JournalGenerator(chat_fn=chat_client.complete)
    blog_gen = BlogGenerator(chat_fn=chat_client.complete)
    ctx.blog_generator = blog_gen
    chat_service = ChatService(chat_fn=chat_client.complete, stream_fn=chat_client.stream, embed_client=embed_client, chroma_store=chroma)
    ctx.journal_generator = journal_gen
    ctx.chat_service = chat_service

    scheduler = AsyncIOScheduler(job_defaults={
        "misfire_grace_time": 3600,
        "coalesce": True,
    })
    scheduler.add_job(
        _journal_job,
        "cron",
        hour=cfg.journal_schedule.hour,
        minute=cfg.journal_schedule.minute,
        id="journal_job",
        args=[journal_gen, event_bus],
    )
    scheduler.add_job(
        _blog_job,
        "cron",
        **blog_cron_kwargs(cfg.blog_schedule),
        id="blog_job",
        args=[blog_gen, event_bus],
    )
    scheduler.add_job(
        _write_missing_entry,
        # At half past, a journal scheduled just before midnight is done.
        "cron", minute=30, id="missing_entries",
        args=[ctx, journal_gen, blog_gen],
        next_run_time=datetime.now().astimezone() + STARTUP_DELAY,
    )
    schedule_purge(scheduler, ctx)
    scheduler.add_job(
        _reset_capture_count_job,
        "cron", hour=0, minute=0, id="reset_capture_count",
        args=[ctx],
    )
    scheduler.start()
    ctx.scheduler = scheduler

    orchestrator = PluginOrchestrator(event_bus=event_bus, scheduler=scheduler, chat_fn=chat_client.complete)
    await orchestrator.start()
    ctx.plugin_orchestrator = orchestrator

    inference_task = asyncio.create_task(inference_queue.run())
    asyncio.create_task(_prepare_search_index(chroma, embed_client, inference_queue))
    catch_up_task = asyncio.create_task(inference_queue.catch_up())
    if not cfg.paused:
        # Wayland: ask the ScreenCast portal for the screen now (the first time, the user
        # answers a prompt). While paused, it starts on Resume instead.
        start_wayland_capture()
    capture_task = asyncio.create_task(_capture_loop(ctx, cfg, inference_queue))

    # Optional Joplin note embedding watcher — off by default for OSS users.
    vault_watcher = None
    if cfg.joplin_enabled:
        try:
            from brn_daemon.joplin_watcher import JoplinWatcher
            vault_watcher = JoplinWatcher(
                embed_client=embed_client,
                collection=chroma.note_collection,
                db_path=Path(cfg.joplin_db_path) if cfg.joplin_db_path else None,
            )
            ctx.vault_watcher = vault_watcher
            loop = asyncio.get_running_loop()
            asyncio.create_task(_start_vault_watcher(vault_watcher, loop))
        except Exception:
            logger.exception("Failed to start JoplinWatcher — continuing without it")

    try:
        yield
    finally:
        capture_task.cancel()
        inference_task.cancel()
        catch_up_task.cancel()
        stop_wayland_capture()
        if vault_watcher is not None:
            try:
                vault_watcher.stop()
            except Exception:
                logger.exception("Vault watcher stop failed")
        try:
            await orchestrator.stop()
        except Exception:
            logger.exception("Plugin orchestrator stop failed")
        scheduler.shutdown()
        if ctx.wipe_on_shutdown:
            # "Delete all my data": every service is stopped, so nothing is writing
            # to ~/.2brn while it's removed. The supervisor (Electron or launchd)
            # restarts the daemon, which then starts fresh — the first-run state.
            await asyncio.gather(capture_task, inference_task, catch_up_task, return_exceptions=True)
            _close_log_file(log_file)  # Windows can't delete an open file
            wipe_brn_home()


async def _prepare_search_index(
    chroma: ChromaStore, embed_client: SearchModel, inference_queue: InferenceQueue,
) -> None:
    """Bring the search index up to date: rebuild one filled by another search model,
    then add activities that were never indexed."""
    try:
        await chroma.rebuild(embed_client)
    except Exception:
        logger.exception("Search index rebuild failed; it resumes at the next start")
    await inference_queue.heal_unembedded()


async def _journal_job(journal_gen: JournalGenerator, event_bus) -> None:
    target_date = dt_date.today()
    try:
        journal_content = await journal_gen.generate(target_date=target_date)
        if journal_content and event_bus:
            await event_bus.emit(EventNames.JOURNAL_GENERATED, {
                "date": target_date.isoformat(),
                "journal_content": journal_content,
            })
    except Exception as exc:
        logger.error("Journal job failed for %s: %s", target_date, describe_error(exc))


async def _blog_job(blog_gen: BlogGenerator, event_bus) -> None:
    target_date = dt_date.today()
    try:
        blog_content = await blog_gen.generate(target_date=target_date)
        if blog_content and event_bus:
            await event_bus.emit(EventNames.BLOG_GENERATED, {
                "date": target_date.isoformat(),
                "blog_content": blog_content,
            })
    except Exception as exc:
        logger.error("Blog job failed for %s: %s", target_date, describe_error(exc))


MISSING_ENTRY_DAYS = 30


async def _write_missing_entry(
    ctx: AppContext, journal_gen: JournalGenerator, blog_gen: BlogGenerator,
) -> None:
    """Write the newest journal or blog post missing from the last 30 days.

    One per run, so a slow local model isn't kept busy for hours. No event is emitted: a
    plugin rule acts on every event at once, so it would send old entries to other apps.
    """
    blog_schedule = load_config().blog_schedule
    today = dt_date.today()
    for days_ago in range(1, MISSING_ENTRY_DAYS + 1):
        day = today - timedelta(days=days_ago)
        date_str = day.isoformat()
        entries: list = [("journals", journal_gen, ctx.journal_generating)]
        if is_blog_day(blog_schedule, day):
            entries.append(("blog_posts", blog_gen, ctx.blog_generating))
        for table, generator, generating in entries:
            if not await is_entry_missing(table, date_str) or date_str in generating:
                continue
            generating.add(date_str)
            try:
                await generator.generate(target_date=day)
                return
            except Exception as exc:
                logger.error("Missing entry for %s (%s) failed: %s", date_str, table, describe_error(exc))
                # A refused day is refused every time, so it mustn't hold up the older ones.
                if not is_rejection(exc):
                    return
            finally:
                generating.discard(date_str)


STARTUP_DELAY = timedelta(minutes=1)


def schedule_purge(scheduler: AsyncIOScheduler, ctx: AppContext) -> None:
    """Delete captures past the retention period daily at 02:00, and shortly after
    start-up. A laptop is often asleep at 02:00, so a missed run never expires: it
    runs as soon as the machine wakes (PRIVACY.md promises old captures are deleted)."""
    scheduler.add_job(
        _purge_job,
        "cron", hour=2, minute=0, id="purge_daily",
        args=[ctx],
        misfire_grace_time=None,
        next_run_time=datetime.now().astimezone() + STARTUP_DELAY,
    )


async def _purge_job(ctx: AppContext) -> None:
    cfg = load_config()
    await purge_old_captures(
        months=cfg.purge_months,
        chroma_store=ctx.chroma_store,
    )
    try:
        await sweep_orphaned_screenshots()
    except Exception:
        logger.exception("Orphan screenshot sweep failed")
    delete_old_db_backup()


async def _reset_capture_count_job(ctx: AppContext) -> None:
    ctx.capture_count_today = 0


async def _start_vault_watcher(vault_watcher, loop) -> None:
    """Bulk-embed existing vault files, then start the file watcher."""
    try:
        await vault_watcher.bulk_embed_all()
    except Exception:
        logger.exception("Vault bulk embed failed")
    vault_watcher.start(loop)


async def _grab_or_hold(ctx: AppContext) -> tuple[list, list] | None:
    """This tick's window snapshot and monitor grabs, or None when capture must be held
    back: the windows on screen can't be read (so excluded apps can't be kept out), or
    the screen can't be grabbed (on Wayland, while the portal session isn't running).
    The reason goes on
    ``ctx.capture_unavailable`` for /status. Both run off the event loop, since the OS can
    take seconds to answer. Grabs never overlap: only the capture loop calls this, and it
    waits for each one."""
    loop = asyncio.get_running_loop()
    try:
        windows = await loop.run_in_executor(None, get_windows_snapshot)
        monitors = await loop.run_in_executor(None, capture_all_monitors_with_rects)
    except CaptureUnavailable as exc:
        if ctx.capture_unavailable != exc.reason:
            logger.warning("Capture is held back: %s", exc.reason)
        ctx.capture_unavailable = exc.reason
        return None
    if ctx.capture_unavailable is not None:
        logger.info("Capture resumed")
    ctx.capture_unavailable = None
    return windows, monitors


async def _capture_loop(ctx: AppContext, cfg, inference_queue: InferenceQueue):
    policy = CapturePolicy(
        heartbeat_seconds=cfg.capture_interval_seconds,
        similarity_threshold=cfg.similarity_threshold,
        change_cooldown_seconds=cfg.change_cooldown_seconds,
        max_idle_tick_seconds=cfg.max_idle_tick_seconds,
    )
    recorder = CaptureRecorder()
    excluded_apps: set[str] = set()
    exclusion_cache_time = 0.0
    EXCLUSION_CACHE_TTL = 30.0

    while True:
        try:
            await asyncio.sleep(policy.next_tick_seconds(asyncio.get_running_loop().time()))
            now = asyncio.get_running_loop().time()

            # Locked: encryption is on but its key isn't loaded. Capture nothing rather
            # than write plaintext screenshots (and their text) the user asked to protect.
            if ctx.paused or is_locked(ctx.screenshot_key):
                continue

            # Refresh exclusions from DB every 30s instead of every tick
            if (now - exclusion_cache_time) >= EXCLUSION_CACHE_TTL or ctx.exclusions_dirty:
                async with get_conn() as conn:
                    cur = await conn.execute("SELECT app_name FROM app_exclusions")
                    excluded_apps = {row[0] for row in await cur.fetchall()}
                exclusion_cache_time = now
                ctx.exclusions_dirty = False

            grabbed = await _grab_or_hold(ctx)
            if grabbed is None:
                continue
            windows, monitors = grabbed

            loop = asyncio.get_running_loop()

            # ── Phase 1: app detection + phash (CPU-bound, off-loop) ──────────
            app_results = await asyncio.gather(*[
                loop.run_in_executor(None, get_app_for_monitor, monitor_rect, windows)
                for _, _, monitor_rect in monitors
            ])
            # Drop a monitor's frame if any window on it is excluded or private, not
            # only the largest one (which is what the frame is labelled with). Frames
            # labelled as 2brn itself are dropped too.
            names = monitor_names([monitor_rect for _, _, monitor_rect in monitors])
            frames = [
                Frame(monitor_index=monitor_idx, image=img, monitor_rect=monitor_rect,
                      app_name=app_name, window_title=window_title, monitor_name=name)
                for (monitor_idx, img, monitor_rect), (app_name, window_title), name
                in zip(monitors, app_results, names)
                if not is_own_window(app_name)
                and not shows_private_window(
                    [(app_name, window_title), *windows_on_monitor(monitor_rect, windows)],
                    excluded_apps,
                )
            ]

            # Hash every frame (needed for change detection), but decide what to
            # keep BEFORE writing anything to disk — saving first orphaned a
            # uniquely-named file on every skipped tick, which purge (driven by
            # DB rows) could never reclaim.
            phashes = await asyncio.gather(*[
                loop.run_in_executor(None, compute_phash, frame.image)
                for frame in frames
            ])

            kept = policy.select(frames, phashes, now)
            if not kept:
                continue

            # Save + OCR + record under the capture lock: turning encryption on waits
            # for it, so a screenshot saved without the key is never missed.
            async with ctx.capture_lock:
                # ── Phase 1b: screenshot save — skipped for unchanged heartbeats ──
                file_paths = await recorder.save_kept_frames(loop, kept, key=ctx.screenshot_key)

                # ── Phase 2: OCR — reused for unchanged heartbeats, else off-loop ─
                ocr_results = await recorder.ocr_kept_frames(loop, kept)

                # ── Phase 3: DB insert + classification routing per kept frame ────
                async with get_conn() as conn:
                    for item, file_path, (ocr_text, reused) in zip(kept, file_paths, ocr_results):
                        await recorder.record(
                            conn, inference_queue, item, file_path, ocr_text, reused,
                        )

            ctx.last_captured_at = datetime.now(UTC).isoformat()
            ctx.capture_count_today += 1

        except asyncio.CancelledError:
            break
        except Exception:
            logger.exception("Capture loop error")


async def _touch_device_throttled(ctx, device_id: int) -> None:
    """Refresh a device's ``last_seen_at`` at most once a minute (best-effort)."""
    now = time.monotonic()
    if now - ctx.device_seen.get(device_id, 0.0) < 60:
        return
    ctx.device_seen[device_id] = now
    try:
        await touch_device(device_id)
    except Exception:
        logger.debug("Could not update last_seen_at for device %s", device_id, exc_info=True)


def _serving_lan() -> bool:
    """True when this process listens on the network for paired phones."""
    from brn_daemon.routes import connection_info

    return connection_info._bound_to_lan()


async def _require_api_token(request: Request, call_next):
    """Authenticate every non-public request.

    The *master* token (``~/.2brn/api_token``, shared with the desktop UI) is
    accepted **only on loopback** — the desktop talks only to 127.0.0.1, so the
    master key never needs to be valid over the LAN. LAN callers (paired phones)
    must present a *device* token, which is independently revocable and reaches
    only the routes the phone app uses (``auth.DEVICE_ROUTES``). Everything else
    (devices, export and delete-all, plugins, logs, most settings) needs the master
    token on loopback.

    Inert until a token is loaded into the app context, so the test harness
    (which doesn't run the lifespan) is unaffected. The liveness probe and CORS
    preflight pass through unauthenticated.
    """
    ctx = request.app.state.context
    expected = ctx.api_token
    path = request.url.path
    if not expected or request.method == "OPTIONS" or path in PUBLIC_PATHS:
        return await call_next(request)

    header = request.headers.get("authorization", "")
    token = header[7:].strip() if header[:7].lower() == "bearer " else ""
    client = request.client
    is_loopback = client is not None and client.host in ("127.0.0.1", "::1")

    is_master = bool(token) and is_loopback and secrets.compare_digest(token, expected)
    if is_master:
        return await call_next(request)

    device_id = await device_id_for_token(token) if token else None
    if device_id is None:
        return JSONResponse({"detail": "Unauthorized"}, status_code=401)
    await _touch_device_throttled(ctx, device_id)

    # A device token reaches only the phone app's own routes (auth.DEVICE_ROUTES).
    if not device_may_call(request.method, path):
        return JSONResponse({"detail": "Forbidden"}, status_code=403)
    request.state.device_id = device_id
    return await call_next(request)


def create_app() -> FastAPI:
    from brn_daemon.routes import (
        activities,
        blog_routes,
        captures,
        chat_routes,
        connection_info,
        data_routes,
        debug_routes,
        devices,
        ingest,
        insights_routes,
        instructions_routes,
        journal_routes,
        plugins_routes,
        sessions_routes,
        settings_routes,
        status,
    )

    app = FastAPI(title="2brn Daemon", lifespan=lifespan)
    # The per-app context holds every long-lived service and mutable runtime
    # field (replacing the former global ``app_state`` dict). It exists from app
    # construction so the test harness — which doesn't run the lifespan — has a
    # populated-on-demand context; lifespan fills in the service singletons.
    app.state.context = AppContext()
    # Loopback bearer-token auth (inner). Added before CORS so CORS stays the
    # outermost layer — it answers preflight and decorates the 401 so the UI can
    # read it. Enforced only once a token is loaded into the context (lifespan).
    app.add_middleware(BaseHTTPMiddleware, dispatch=_require_api_token)
    # Allow the Vite dev server and the Electron renderer only. The bearer token
    # is the real gate; this drops the previous any-localhost-port allowance
    # that let any local web page reach the API.
    app.add_middleware(
        CORSMiddleware,
        allow_origins=["http://localhost:5173", "http://127.0.0.1:5173"],
        allow_origin_regex=r"file://.*",
        allow_methods=["*"],
        allow_headers=["*"],
    )
    app.include_router(status.router)
    app.include_router(captures.router)
    app.include_router(activities.router)
    app.include_router(journal_routes.router)
    app.include_router(chat_routes.router)
    app.include_router(settings_routes.router)
    app.include_router(insights_routes.router)
    app.include_router(debug_routes.router)
    app.include_router(blog_routes.router)
    app.include_router(instructions_routes.router)
    app.include_router(plugins_routes.router)
    app.include_router(sessions_routes.router)
    app.include_router(connection_info.router)
    app.include_router(ingest.router)
    app.include_router(devices.router)
    app.include_router(data_routes.router)
    return app


app = create_app()


def server_config(host: str) -> uvicorn.Config:
    return uvicorn.Config(
        "brn_daemon.main:app", host=host, port=7842,
        # Open requests get 5 s to finish on shutdown, leaving the lifespan shutdown time
        # to run before the desktop app gives up waiting (10 s).
        timeout_graceful_shutdown=5,
        # uvicorn's own logging setup would keep its errors out of our log. Requests aren't
        # logged: the app asks for /status every few seconds, all day.
        log_config=None, access_log=False,
    )


if __name__ == "__main__":
    from brn_daemon.config import load_config

    # Opt-in LAN access for the mobile companion (off by default). The per-machine
    # bearer token gates every non-public endpoint regardless of the bind address.
    cfg = load_config()
    host = "0.0.0.0" if cfg.lan_access else "127.0.0.1"
    if cfg.lan_access:
        logger.info("LAN access enabled — binding 0.0.0.0:7842 (bearer-token gated)")
    # Record the address we actually bind so /connection-info can report the real state.
    # uvicorn re-imports *this* file as brn_daemon.main, but routes.connection_info is
    # already in sys.modules, so its module-level BOUND_HOST is shared with that import.
    from brn_daemon.routes import connection_info as _connection_info

    _connection_info.BOUND_HOST = host
    # Run through shutdown.serve so POST /shutdown and "Delete all my data" can stop the
    # server cleanly on every OS.
    from brn_daemon.shutdown import serve

    serve(server_config(host))
