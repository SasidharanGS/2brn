"""What chat tells the model about a period: its totals and its timeline (#382).

Semantic search finds entries *similar to the question*, which can't answer "how
focused was I today?" or "summarise my day". For a dated question chat therefore
also gets the period's totals, computed exactly as Insights computes them, and its
longest sessions in time order.
"""

from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass
from datetime import datetime

import aiosqlite

from brn_daemon.capture_policy import OWN_APP_NAME
from brn_daemon.chat_dates import Period
from brn_daemon.db import get_conn
from brn_daemon.routes import insights_routes as insights
from brn_daemon.sessions import UNCLASSIFIED, Block, compute_totals
from brn_daemon.timeutil import utc_to_local

MAX_TIMELINE_ENTRIES = 40


@dataclass(frozen=True)
class Entry:
    """One numbered piece of evidence given to the model."""

    kind: str  # "activity" or "note"
    title: str  # the app, or the note's title
    text: str
    start: datetime | None = None  # local time
    end: datetime | None = None
    detail: str = ""  # category and state, or the note's notebook
    capture_id: int | None = None  # whose screenshot shows it

    def as_source(self) -> dict:
        """What the UI needs to list this entry under an answer."""
        return {
            "kind": self.kind,
            "title": self.title,
            "text": self.text,
            "detail": self.detail,
            "start": self.start.isoformat() if self.start else None,
            "end": self.end.isoformat() if self.end else None,
            "capture_id": self.capture_id,
        }

    def when(self) -> str:
        if self.start is None:
            return "undated"
        if self.end is None or self.end <= self.start:
            return f"{self.start:%Y-%m-%d %H:%M}"
        return f"{self.start:%Y-%m-%d %H:%M}–{self.end:%H:%M}"


def _duration(seconds: float) -> str:
    minutes = round(seconds / 60)
    return f"{minutes // 60}h {minutes % 60}m" if minutes >= 60 else f"{minutes}m"


def _totals_text(blocks: list[Block]) -> str:
    observed = compute_totals(blocks)["observed_seconds"]
    shares = insights._state_pcts_from_blocks(blocks, observed)

    def line(label: str, buckets: list[dict], key: str) -> str:
        listed = ", ".join(f"{b[key]} {_duration(b['seconds'])} ({b['pct']}%)" for b in buckets)
        return f"{label}: {listed or 'none'}"

    # Without this, a model outage reads as "0% focused".
    unclassified = round(100 - shares["active_pct"], 1)
    warning = (
        [
            f"WARNING: {unclassified}% of this time was never classified, so its state and category "
            "are unknown. Tell the user the focused share and breakdowns are incomplete."
        ]
        if unclassified >= 10
        else []
    )
    return "\n".join(
        [
            f"Observed screen time: {_duration(observed)}",
            *warning,
            f'Focused share: {shares["productive_pct"]}% of observed time (productive + focused; the figure 2brn shows as "focused")',
            line("By state", insights._state_buckets(blocks, observed), "productivity_state"),
            line("By category", insights._category_buckets(blocks, observed), "task_category"),
            line("Top apps", insights._app_buckets(blocks, observed, limit=8), "app_name"),
        ]
    )


def _timeline(blocks: list[Block], categories: list[str] | None) -> list[Entry]:
    """The longest described sessions, in time order. Over several days each day gets an
    equal share of the room, so one busy day can't push the others out."""
    by_day: dict[str, list[Block]] = defaultdict(list)
    for b in blocks:
        if not b.summary or b.task_category == UNCLASSIFIED:
            continue
        if (b.app_name or "").casefold() == OWN_APP_NAME:
            continue
        if categories and b.task_category not in categories:
            continue
        by_day[utc_to_local(b.start).date().isoformat()].append(b)
    if not by_day:
        return []
    per_day = max(1, MAX_TIMELINE_ENTRIES // len(by_day))
    longest = [
        b
        for day in by_day.values()
        for b in sorted(day, key=lambda b: -b.duration_seconds)[:per_day]
    ]
    return [
        Entry(
            kind="activity",
            title=b.app_name or "unknown app",
            text=b.summary or "",
            start=utc_to_local(b.start),
            end=utc_to_local(b.end),
            detail=", ".join(v for v in (b.task_category, b.dominant_state) if v),
            capture_id=b.capture_id,
        )
        for b in sorted(longest, key=lambda b: b.start)
    ]


async def describe_period(
    period: Period, categories: list[str] | None = None
) -> tuple[str, list[Entry]]:
    """``(totals, timeline)`` for a period; ``("", [])`` when nothing was recorded in it.

    The totals always cover every category: they answer "how much of my time…".
    """
    lo, hi = period.utc_bounds()
    policy = await insights._session_policy()
    async with get_conn() as conn:
        conn.row_factory = aiosqlite.Row
        blocks = await insights._blocks_for_range(conn, lo, hi, policy)
    if not blocks:
        return "", []
    return _totals_text(blocks), _timeline(blocks, categories)
