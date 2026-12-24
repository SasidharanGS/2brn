import calendar
import logging
import re

import aiosqlite
from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field

from brn_daemon.context import AppContext, get_context
from brn_daemon.db import get_conn
from brn_daemon.timeutil import local_day_bounds_utc, local_range_bounds_utc, utc_iso_to_local_date

logger = logging.getLogger(__name__)

router = APIRouter()

class ActivityRecord(BaseModel):
    id: int
    capture_id: int | None
    started_at: str
    summary: str | None
    tags: str | None
    task_category: str | None
    task_category_confidence: float | None
    productivity_state: str | None
    productivity_confidence: float | None
    category_overridden_by_user: bool
    # From the activity's capture, so the timeline can label a row whose
    # summary is empty instead of showing a blank line.
    app_name: str | None = None
    window_title: str | None = None

@router.get("/activities", response_model=list[ActivityRecord])
async def get_activities(
    date: str = Query(None),
    task_category: str = Query(None),
    productivity_state: str = Query(None),
):
    conditions = []
    params = []
    if date:
        # The user's local day, as UTC range bounds (started_at is stored in UTC), so
        # idx_activities_started_at is used. Matches journals and /captures (timeutil).
        try:
            lo, hi = local_day_bounds_utc(date)
        except ValueError:
            raise HTTPException(400, f"Invalid date '{date}', expected YYYY-MM-DD") from None
        conditions.append("a.started_at >= ?")
        conditions.append("a.started_at <= ?")
        params.extend([lo, hi])
    if task_category:
        conditions.append("a.task_category = ?")
        params.append(task_category)
    if productivity_state:
        conditions.append("a.productivity_state = ?")
        params.append(productivity_state)
    where = ("WHERE " + " AND ".join(conditions)) if conditions else ""
    async with get_conn() as conn:
        conn.row_factory = aiosqlite.Row
        cur = await conn.execute(
            f"SELECT a.id, a.capture_id, a.started_at, a.summary, a.tags, "
            f"a.task_category, a.task_category_confidence, a.productivity_state, "
            f"a.productivity_confidence, a.category_overridden_by_user, "
            f"c.app_name, c.window_title "
            f"FROM activities a LEFT JOIN captures c ON c.id = a.capture_id "
            f"{where} ORDER BY a.started_at",
            params
        )
        rows = await cur.fetchall()
    return [
        ActivityRecord(**{
            **dict(r),
            "started_at": r["started_at"] + "Z" if r["started_at"] and not r["started_at"].endswith("Z") else r["started_at"],
        })
        for r in rows
    ]

@router.get("/activities/dates", response_model=list[str])
async def get_activity_dates(month: str = Query(..., description="YYYY-MM")):
    """Return the distinct dates (YYYY-MM-DD) in `month` that have activity data.

    Backs the calendar's days-with-data dots. A single indexed range scan +
    GROUP BY — cheap enough to call on every month change.
    """
    if not re.fullmatch(r"\d{4}-\d{2}", month):
        raise HTTPException(400, "month must be formatted YYYY-MM")
    year, mon = int(month[:4]), int(month[5:])
    if not 1 <= mon <= 12:
        raise HTTPException(400, "month must be formatted YYYY-MM")
    days = calendar.monthrange(year, mon)[1]
    # The local month as UTC bounds (indexed range scan). Days are local dates, so
    # each activity minute is converted in Python: SQLite can't apply the local
    # timezone, and a whole-hour shortcut would misplace the boundary in a +5:30
    # zone. One row per distinct minute keeps this small.
    lo, hi = local_range_bounds_utc(f"{month}-{days:02d}", span_days=days)
    async with get_conn() as conn:
        cur = await conn.execute(
            "SELECT DISTINCT substr(started_at, 1, 16) FROM activities "
            "WHERE started_at >= ? AND started_at <= ?",
            (lo, hi),
        )
        rows = await cur.fetchall()
    return sorted({utc_iso_to_local_date(f"{r[0]}:00") for r in rows})


class BackfillRequest(BaseModel):
    days: int = Field(default=7, ge=1, le=365)
    # Opt-in: also classify sparse-text captures (videos, images) from their
    # app/window metadata — spends ~1 LLM call per distinct window title.
    include_sparse: bool = False


@router.post("/activities/backfill")
async def backfill_activities(
    body: BackfillRequest | None = None,
    ctx: AppContext = Depends(get_context),
):
    """Re-run inference for captures with readable OCR text but no activity.

    Repairs the permanent classification gaps left by provider outages and
    inference-queue overflows; such captures otherwise stay 'unclassified'
    in the timeline forever. Also runs automatically at daemon startup.
    """
    queue = ctx.inference_queue
    if queue is None:
        raise HTTPException(503, "Inference queue is not running")
    body = body or BackfillRequest()
    result = await queue.backfill_unclassified(days=body.days, include_sparse=body.include_sparse)
    return {"ok": True, **result}


class OverrideRequest(BaseModel):
    task_category: str
    productivity_state: str


@router.patch("/activities/{activity_id}/override")
async def override_activity(
    activity_id: int, body: OverrideRequest, ctx: AppContext = Depends(get_context),
):
    from brn_daemon.inference import VALID_CATEGORIES, VALID_STATES
    if body.task_category not in VALID_CATEGORIES or body.productivity_state not in VALID_STATES:
        raise HTTPException(400, "Invalid category or state")
    async with get_conn() as conn:
        cur = await conn.execute(
            "UPDATE activities SET task_category = ?, productivity_state = ?, "
            "category_overridden_by_user = 1 WHERE id = ?",
            (body.task_category, body.productivity_state, activity_id)
        )
        await conn.commit()
        if cur.rowcount == 0:
            raise HTTPException(404, "Activity not found")
    if ctx.chroma_store is not None:
        try:
            await ctx.chroma_store.set_activity_labels(
                f"activity-{activity_id}", body.task_category, body.productivity_state,
            )
        except Exception:
            logger.exception("Could not update activity %d in the search index", activity_id)
    return {"ok": True}
