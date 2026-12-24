import asyncio
import json
import logging
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta

from brn_daemon.db import get_conn
from brn_daemon.llm import describe_error, is_rejection, parse_json_object
from brn_daemon.ocr import is_text_sparse
from brn_daemon.timeutil import DB_TS_FMT, utc_iso_to_local_date, utc_now_iso

logger = logging.getLogger(__name__)

VALID_CATEGORIES = {"work", "research", "play", "learning", "communication", "creative", "admin", "other"}
VALID_STATES = {"productive", "focused", "chilling", "procrastinating", "distracted", "in-meeting", "idle"}

# Caps the number of pending inference jobs. When the gateway is down for a long
# period the loop keeps capturing — without a cap this queue grows until OOM.
INFERENCE_QUEUE_MAX = 500

# Number of concurrent LLM inference workers. Each worker independently dequeues
# and calls the provider, so up to this many requests can be in-flight at once
# (a model on this computer still gets one at a time: llm._Turns).
# At ~3-5s per call, 5 workers sustain ~1 inference/second without queue build-up.
INFERENCE_CONCURRENCY = 5

# The catch-up feeds the backlog in batches this small, so a new capture never waits long
# behind it, and rests this long when there is nothing to do or the provider is failing.
CATCH_UP_BATCH = 20
CATCH_UP_REST_SECONDS = 600
CATCH_UP_GRACE_MINUTES = 15

# Maximum characters of OCR text to include in the inference prompt.
# Longer screenshots are silently truncated to keep token usage predictable.
MAX_OCR_CHARS = 2000

INFERENCE_SYSTEM_PROMPT = """You are analyzing screen activity. Given screen content, return ONLY a valid JSON object with these exact keys:
- summary: string, 1-2 sentences describing what the user was doing
- tags: array of strings, specific activity keywords (max 5)
- task_category: one of exactly: work, research, play, learning, communication, creative, admin, other
- task_category_confidence: float between 0 and 1
- productivity_state: one of exactly: productive, focused, chilling, procrastinating, distracted, in-meeting, idle
- productivity_confidence: float between 0 and 1
- app_name: string or null — ONLY set this when a user-defined rule explicitly says to override the app name (e.g. "classify YouTube as YouTube"). Otherwise always return null.
Return ONLY the JSON. No explanation. No markdown."""


def _build_inference_system_prompt(active_instructions: list[str]) -> str:
    if not active_instructions:
        return INFERENCE_SYSTEM_PROMPT
    hints = "\n".join(f"- {inst}" for inst in active_instructions)
    return INFERENCE_SYSTEM_PROMPT + f"\n\nUser-defined rules (follow these):\n{hints}"


@dataclass
class InferenceResult:
    summary: str = ""
    tags: list[str] = field(default_factory=list)
    task_category: str = "other"
    task_category_confidence: float = 0.0
    productivity_state: str = "idle"
    productivity_confidence: float = 0.0
    app_name_override: str | None = None


def build_inference_prompt(app_name: str, window_title: str, ocr_text: str) -> str:
    """Build the user prompt for one capture.

    Sparse OCR text (videos, images, games) carries no signal — worse, a few
    noise characters would read as the screen's content. Those captures are
    classified from the app name and window title alone, which usually name
    exactly what is on screen ("movie.mp4 — VLC", a YouTube tab title).
    """
    if is_text_sparse(ocr_text):
        return (
            f"App: {app_name} | Window: {window_title}\n"
            "No readable text could be extracted from the screen (video, image, or other "
            "graphical content). Classify from the app name and window title alone."
        )
    return f"App: {app_name} | Window: {window_title}\nOCR text:\n{ocr_text[:MAX_OCR_CHARS]}"


def parse_inference_response(raw: str) -> InferenceResult | None:
    """Parse the model's JSON reply, or return None when it can't be read.

    None means "no classification": the caller stores no activity, so the
    capture stays unclassified and the backfill retries it later. Returning
    defaults instead would save a blank other/idle activity that heartbeat
    clones then copy onto later captures.
    """
    try:
        data = parse_json_object(raw)
        category = str(data.get("task_category", "other")).lower()
        if category not in VALID_CATEGORIES:
            category = "other"
        state = str(data.get("productivity_state", "idle")).lower()
        if state not in VALID_STATES:
            state = "idle"
        tags = data.get("tags") or []
        if isinstance(tags, str):  # "a, b" instead of a list
            tags = [tag.strip() for tag in tags.split(",")]
        return InferenceResult(
            summary=str(data.get("summary", "")),
            tags=list(tags),
            task_category=category,
            task_category_confidence=float(data.get("task_category_confidence", 0.0)),
            productivity_state=state,
            productivity_confidence=float(data.get("productivity_confidence", 0.0)),
            app_name_override=data.get("app_name") or None,
        )
    except Exception as exc:
        # Expected now and then, so no stack trace. The reply itself stays out of the log:
        # it can describe or quote what was on the screen.
        logger.warning("Failed to parse inference response: %s, %d characters", type(exc).__name__, len(raw))
        return None


async def clone_activity(conn, *, source_capture_id: int, capture_id: int, started_at: str) -> bool:
    """Copy ``source_capture_id``'s activity onto ``capture_id`` without an LLM call.

    Used for unchanged heartbeat captures: the frame is pixel-similar to the
    previous kept frame, so its classification cannot differ — but the activity
    row must still exist, because sessions treat activity-less captures as
    *unclassified* samples and would split otherwise-continuous blocks.

    ``chroma_id`` is copied rather than left NULL: the embedding for this
    content already exists, and a NULL chroma_id would make the startup
    heal-pass re-embed every clone. Purge deletes chroma docs by id, which is
    idempotent across duplicates, and a clone is purged in the same window as
    its source.

    Returns False when the source capture has no activity (inference pending,
    failed, or skipped for sparse text) — the caller decides the fallback.
    """
    cur = await conn.execute(
        """INSERT INTO activities
           (capture_id, started_at, summary, tags, chroma_id, task_category,
            task_category_confidence, productivity_state, productivity_confidence,
            category_overridden_by_user, app_name_override)
           SELECT ?, ?, summary, tags, chroma_id, task_category,
                  task_category_confidence, productivity_state, productivity_confidence,
                  category_overridden_by_user, app_name_override
           FROM activities WHERE capture_id = ?
           ORDER BY id DESC LIMIT 1""",
        (capture_id, started_at, source_capture_id),
    )
    await conn.commit()
    return cur.rowcount > 0


def _catch_up_cutoff() -> str:
    """Captures newer than this may still be on their way to the queue."""
    return (datetime.now(UTC) - timedelta(minutes=CATCH_UP_GRACE_MINUTES)).strftime(DB_TS_FMT)


class InferenceQueue:
    def __init__(self, chat_fn, db_path_fn, embedding_service=None, event_bus=None):
        self._queue: asyncio.Queue = asyncio.Queue(maxsize=INFERENCE_QUEUE_MAX)
        self._chat_fn = chat_fn
        self._db_path_fn = db_path_fn
        self._embedding_service = embedding_service
        self._event_bus = event_bus  # plugins.EventBus or None
        self._instructions_cache: list[str] | None = None
        self._instructions_cache_at: float = 0.0
        self._INSTRUCTIONS_CACHE_TTL = 30.0
        self._failed_captures: set[int] = set()
        self._pending: set[int] = set()  # queued or being classified
        self._provider_failing = False
        self._wake_catch_up = asyncio.Event()
        self._dropped: int = 0

    async def enqueue(self, capture_id: int, app_name: str, window_title: str, ocr_text: str,
                      captured_at: str | None = None) -> None:
        if capture_id in self._pending:
            return
        try:
            self._queue.put_nowait((capture_id, app_name, window_title, ocr_text, captured_at))
            self._pending.add(capture_id)
        except asyncio.QueueFull:
            self._dropped += 1
            logger.warning(
                "Inference queue full (%d items) — dropping capture %d (%d dropped total). "
                "Gateway may be unreachable.",
                INFERENCE_QUEUE_MAX, capture_id, self._dropped,
            )

    async def _load_instructions(self) -> list[str]:
        """Return active instruction bodies, using a 30-second in-memory cache."""
        loop = asyncio.get_running_loop()
        now = loop.time()
        if (
            self._instructions_cache is not None
            and (now - self._instructions_cache_at) < self._INSTRUCTIONS_CACHE_TTL
        ):
            return self._instructions_cache
        try:
            async with get_conn(self._db_path_fn()) as conn:
                cur = await conn.execute(
                    "SELECT body FROM user_instructions WHERE enabled = 1 ORDER BY created_at ASC"
                )
                rows = await cur.fetchall()
            self._instructions_cache = [r[0] for r in rows]
            self._instructions_cache_at = now
        except Exception:
            self._instructions_cache = self._instructions_cache or []
        return self._instructions_cache  # type: ignore[return-value]

    def invalidate_instructions_cache(self) -> None:
        """Force next _load_instructions call to re-query the DB."""
        self._instructions_cache = None
        self._instructions_cache_at = 0.0

    async def _lookup_captured_at(self, capture_id: int) -> str | None:
        """Return the capture's own timestamp, or None if the row is gone."""
        try:
            async with get_conn(self._db_path_fn()) as conn:
                cur = await conn.execute(
                    "SELECT captured_at FROM captures WHERE id = ?", (capture_id,)
                )
                row = await cur.fetchone()
            return row[0] if row else None
        except Exception:
            return None

    async def catch_up(self) -> None:
        """Classify captures that have readable text but no activity, until cancelled.

        A capture ends up that way when the provider was down or the queue overflowed.
        Whenever the queue is empty, the newest of them are queued in a small batch. While
        the provider is failing, a single one is tried now and then to notice when it is back.
        """
        while True:
            await self._queue.join()
            queued = 0
            try:
                queued, _ = await self._queue_unclassified(1 if self._provider_failing else CATCH_UP_BATCH)
            except Exception:
                logger.exception("Catch-up failed; trying again later")
            await self._queue.join()
            if not queued or self._provider_failing:
                self._wake_catch_up.clear()
                try:
                    await asyncio.wait_for(self._wake_catch_up.wait(), CATCH_UP_REST_SECONDS)
                except TimeoutError:
                    pass

    async def retry_rejected(self) -> None:
        """Give rejected captures another chance: with a changed provider, or when asked."""
        async with get_conn(self._db_path_fn()) as conn:
            await conn.execute("UPDATE captures SET classify_failed = 0 WHERE classify_failed = 1")
            await conn.commit()
        self._failed_captures.clear()
        self._provider_failing = False
        self._wake_catch_up.set()

    async def backfill_unclassified(self, *, include_sparse: bool = False) -> dict[str, int]:
        """Queue every unclassified capture now, rejected ones included (POST
        /activities/backfill). ``remaining`` says how many didn't fit in the queue; the
        catch-up gets to them.

        With ``include_sparse`` (opt-in: it spends LLM calls on historical
        data), sparse-text captures that carry app/window metadata are also
        classified — see _backfill_sparse for the per-metadata dedup that
        keeps this to ~1 LLM call per distinct (app, window title).
        """
        await self.retry_rejected()
        queued, total = await self._queue_unclassified(max(0, INFERENCE_QUEUE_MAX - self._queue.qsize()))
        result = {"queued": queued, "remaining": total - queued}
        if include_sparse:
            result.update(await self._backfill_sparse(_catch_up_cutoff()))
        return result

    async def _queue_unclassified(self, limit: int) -> tuple[int, int]:
        """Queue up to `limit` captures with readable text and no activity, newest first.
        Returns how many were queued, and how many there are."""
        queued = total = 0
        async with get_conn(self._db_path_fn()) as conn:
            # length(trim(...)) >= 20 mirrors is_text_sparse as a coarse SQL
            # pre-filter; the Python check below stays the authority.
            cur = await conn.execute(
                """SELECT c.id, c.app_name, c.window_title, c.ocr_text, c.captured_at
                   FROM captures c LEFT JOIN activities a ON a.capture_id = c.id
                   WHERE a.id IS NULL AND c.classify_failed = 0 AND c.captured_at < ?
                     AND length(trim(COALESCE(c.ocr_text, ''))) >= 20
                   ORDER BY c.captured_at DESC""",
                (_catch_up_cutoff(),),
            )
            async for capture_id, app_name, window_title, ocr_text, captured_at in cur:
                if capture_id in self._pending or is_text_sparse(ocr_text):
                    continue
                total += 1
                if queued < limit:
                    await self.enqueue(capture_id, app_name or "", window_title or "", ocr_text, captured_at)
                    queued += 1
        if queued:
            logger.info("Catch-up: queued %d of %d unclassified captures", queued, total)
        return queued, total

    async def _backfill_sparse(self, until: str) -> dict[str, int]:
        """Classify historical sparse-text captures from app/window metadata.

        Metadata-only classification depends only on (app_name, window_title),
        so activity-less sparse captures are grouped by that pair. A group
        whose metadata already has a classified capture anywhere in the DB is
        cloned directly — no LLM call. Otherwise one representative (the
        oldest) is enqueued for metadata-only inference and the rest are
        ``sparse_deferred``: a later run finds the landed activity and clones
        them. Captures with neither app nor title are skipped entirely.
        """
        cloned = 0
        rep_queued = 0
        deferred = 0
        async with get_conn(self._db_path_fn()) as conn:
            cur = await conn.execute(
                """SELECT c.id, c.captured_at,
                          COALESCE(c.app_name, '') AS app_name,
                          COALESCE(c.window_title, '') AS window_title,
                          COALESCE(c.ocr_text, '') AS ocr_text
                   FROM captures c LEFT JOIN activities a ON a.capture_id = c.id
                   WHERE a.id IS NULL
                     AND length(trim(COALESCE(c.ocr_text, ''))) < 20
                     AND (COALESCE(c.app_name, '') != '' OR COALESCE(c.window_title, '') != '')
                     AND c.captured_at < ?
                   ORDER BY c.captured_at""",
                (until,),
            )
            rows = await cur.fetchall()

            groups: dict[tuple[str, str], list] = {}
            for row in rows:
                groups.setdefault((row[2], row[3]), []).append(row)

            for (app_name, window_title), members in groups.items():
                cur = await conn.execute(
                    """SELECT a.capture_id FROM activities a
                       JOIN captures s ON s.id = a.capture_id
                       WHERE COALESCE(s.app_name, '') = ? AND COALESCE(s.window_title, '') = ?
                       ORDER BY a.id DESC LIMIT 1""",
                    (app_name, window_title),
                )
                source = await cur.fetchone()
                if source is not None:
                    for capture_id, captured_at, *_ in members:
                        ok = await clone_activity(
                            conn, source_capture_id=source[0],
                            capture_id=capture_id, started_at=captured_at,
                        )
                        cloned += 1 if ok else 0
                    continue
                if self._queue.qsize() < INFERENCE_QUEUE_MAX:
                    rep = members[0]
                    await self.enqueue(rep[0], app_name, window_title, rep[4], rep[1])
                    rep_queued += 1
                    deferred += len(members) - 1
                else:
                    deferred += len(members)
        if cloned or rep_queued:
            logger.info(
                "Sparse backfill: cloned %d, queued %d representatives, %d deferred to a later run",
                cloned, rep_queued, deferred,
            )
        return {"sparse_cloned": cloned, "sparse_queued": rep_queued, "sparse_deferred": deferred}

    async def heal_unembedded(self) -> int:
        """Embed activities that aren't in the search index. Called at daemon startup and
        by POST /settings/resync-chroma."""
        if not self._embedding_service:
            return 0
        import aiosqlite
        healed = 0
        BATCH = 200
        while True:
            async with get_conn(self._db_path_fn()) as conn:
                conn.row_factory = aiosqlite.Row
                cur = await conn.execute(
                    """SELECT a.id, a.summary, a.tags, a.task_category, a.productivity_state,
                              a.started_at, c.app_name
                       FROM activities a
                       LEFT JOIN captures c ON c.id = a.capture_id
                       WHERE COALESCE(a.chroma_id, '') = '' AND a.summary IS NOT NULL AND trim(a.summary) != ''
                       LIMIT ?""",
                    (BATCH,),
                )
                rows = list(await cur.fetchall())
            if not rows:
                break
            batch_healed = 0
            for row in rows:
                try:
                    metadata = {
                        "timestamp": row["started_at"] or "",
                        "app_name": row["app_name"] or "",
                        "tags": row["tags"] or "[]",
                        "date": utc_iso_to_local_date(row["started_at"]),
                        "task_category": row["task_category"] or "",
                        "productivity_state": row["productivity_state"] or "",
                        "source": "activity",
                    }
                    # embed_activity logs and swallows its own errors, so count
                    # only real successes: otherwise a down provider looks like
                    # progress and the same rows are selected forever.
                    if await self._embedding_service.embed_activity(
                        activity_id=row["id"],
                        summary=row["summary"],
                        metadata=metadata,
                    ):
                        batch_healed += 1
                except Exception:
                    logger.exception("Heal-pass failed for activity #%d", row["id"])
            healed += batch_healed
            # Stop if a whole batch made no progress  so a
            # persistent failure can't loop forever; otherwise continue until drained.
            if batch_healed == 0 or len(rows) < BATCH:
                break
        if healed:
            logger.info("Heal-pass: re-embedded %d activities with chroma_id IS NULL", healed)
        return healed

    @property
    def failed_capture_ids(self) -> list[int]:
        """Return capture IDs that failed inference (for /debug/status)."""
        return sorted(self._failed_captures)

    @property
    def dropped_count(self) -> int:
        """Captures dropped because the inference queue was full (gateway backlog)."""
        return self._dropped

    @property
    def queue_depth(self) -> int:
        """Number of captures currently waiting for inference."""
        return self._queue.qsize()

    def set_chat_fn(self, chat_fn) -> None:
        """Swap the chat fn after a config change (avoids poking a private attr)."""
        self._chat_fn = chat_fn

    async def _process_one(self, capture_id: int, app_name: str, window_title: str, ocr_text: str,
                           captured_at: str | None = None) -> None:
        """Process a single inference item: call LLM, write to SQLite, embed.

        ``started_at`` is the capture's own timestamp (when the screenshot was
        taken), never the inference time — a queue backlog must not re-date
        activities to when they were processed. Falls back to the capture row's
        ``captured_at`` (then to now) when the caller didn't supply it.
        """
        try:
            if captured_at is None:
                captured_at = await self._lookup_captured_at(capture_id)
            started_at = captured_at or utc_now_iso()
            active_instructions = await self._load_instructions()
            system_prompt = _build_inference_system_prompt(active_instructions)
            user_prompt = build_inference_prompt(app_name, window_title, ocr_text)
            result = None
            for _ in range(2):  # small models sometimes miss the format once
                try:
                    reply = await self._chat_fn([
                        {"role": "system", "content": system_prompt},
                        {"role": "user", "content": user_prompt},
                    ])
                except Exception as exc:
                    self._failed_captures.add(capture_id)
                    if is_rejection(exc):
                        logger.warning("Capture #%d: rejected by the provider: %s", capture_id, describe_error(exc))
                        await self._mark_failed(capture_id)
                    else:
                        logger.warning("Capture #%d: the provider failed: %s", capture_id, describe_error(exc))
                        self._provider_failing = True
                    return
                self._provider_failing = False
                result = parse_inference_response(reply)
                if result is not None:
                    break
            if result is None:
                logger.warning("Capture #%d: unreadable model reply, left unclassified", capture_id)
                self._failed_captures.add(capture_id)
                await self._mark_failed(capture_id)
                return
            async with get_conn(self._db_path_fn()) as conn:
                cur = await conn.execute(
                    """INSERT INTO activities
                       (capture_id, started_at, summary, tags, task_category,
                        task_category_confidence, productivity_state, productivity_confidence,
                        app_name_override)
                       VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                    (capture_id, started_at, result.summary, json.dumps(result.tags),
                     result.task_category, result.task_category_confidence,
                     result.productivity_state, result.productivity_confidence,
                     result.app_name_override),
                )
                await conn.commit()
                activity_id = cur.lastrowid
            self._failed_captures.discard(capture_id)

            # Embed into ChromaDB immediately so chat can find it
            if self._embedding_service and result.summary:
                metadata = {
                    "timestamp": started_at,
                    "app_name": app_name or "",
                    "tags": json.dumps(result.tags),
                    "date": utc_iso_to_local_date(started_at),
                    "task_category": result.task_category,
                    "productivity_state": result.productivity_state,
                    "source": "activity",
                }
                try:
                    await self._embedding_service.embed_activity(
                        activity_id=activity_id,
                        summary=result.summary,
                        metadata=metadata,
                    )
                except Exception:
                    logger.exception(
                        "Embedding failed for activity #%d (capture #%d) — chroma_id will remain NULL; heal-pass will retry on next startup",
                        activity_id, capture_id,
                    )
            logger.info("Capture #%d → inference done → activity #%d → embed queued", capture_id, activity_id)

            if self._event_bus is not None:
                # Fire-and-forget: handler exceptions are swallowed inside the bus.
                from brn_daemon.plugins.events import EventNames as _EN
                await self._event_bus.emit(_EN.CAPTURE_INFERRED, {
                    "summary": result.summary,
                    "task_category": result.task_category,
                    "productivity_state": result.productivity_state,
                    "app_name": result.app_name_override or app_name or "",
                    "timestamp": started_at,
                    "tags": result.tags,
                })
        except Exception:
            logger.exception("Inference failed for capture %d", capture_id)
            self._failed_captures.add(capture_id)

    async def _mark_failed(self, capture_id: int) -> None:
        async with get_conn(self._db_path_fn()) as conn:
            await conn.execute("UPDATE captures SET classify_failed = 1 WHERE id = ?", (capture_id,))
            await conn.commit()

    async def _worker(self) -> None:
        """A single concurrent worker: dequeues items and processes them indefinitely."""
        while True:
            capture_id, app_name, window_title, ocr_text, captured_at = await self._queue.get()
            try:
                await self._process_one(capture_id, app_name, window_title, ocr_text, captured_at)
            finally:
                self._pending.discard(capture_id)
                self._queue.task_done()

    async def run(self) -> None:
        """Spawn INFERENCE_CONCURRENCY workers and run them until cancelled."""
        workers = [asyncio.create_task(self._worker()) for _ in range(INFERENCE_CONCURRENCY)]
        try:
            await asyncio.gather(*workers)
        except asyncio.CancelledError:
            for w in workers:
                w.cancel()
            await asyncio.gather(*workers, return_exceptions=True)
            raise
