"""Which period a chat question is about (#382).

A question that names its own dates ("what did I do yesterday?", "last week",
"5 Dec") must be answered from those dates, whatever day the calendar shows.
``parse_period`` reads them with fixed rules rather than an extra LLM call: it adds
no wait, and the same question always means the same dates.

Everything here is in the user's local time, as naive datetimes.
"""

from __future__ import annotations

import re
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, date, datetime, time, timedelta

from brn_daemon.timeutil import DB_TS_FMT

_WEEKDAYS = ["monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday"]
_MONTHS = ["jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"]
_MONTH = (
    r"(jan(?:uary)?|feb(?:ruary)?|mar(?:ch)?|apr(?:il)?|may|june?|july?|aug(?:ust)?|"
    r"sept?(?:ember)?|oct(?:ober)?|nov(?:ember)?|dec(?:ember)?)"
)
_NUMBERS = {
    "two": 2,
    "three": 3,
    "four": 4,
    "five": 5,
    "six": 6,
    "seven": 7,
    "couple of": 2,
    "few": 3,
}
_COUNT = r"(\d{1,2}|" + "|".join(_NUMBERS) + ")"
_DAY_PARTS = {"morning": (0, 12), "afternoon": (12, 17), "evening": (17, 24), "night": (18, 24)}


@dataclass(frozen=True)
class Period:
    """A half-open span of local time, ``start <= t < end``."""

    start: datetime
    end: datetime

    def days(self) -> list[str]:
        """Each local date it touches, as YYYY-MM-DD."""
        last = (self.end - timedelta(microseconds=1)).date()
        first = self.start.date()
        return [(first + timedelta(days=i)).isoformat() for i in range((last - first).days + 1)]

    def utc_bounds(self) -> tuple[str, str]:
        """Inclusive naive-UTC bounds, in the format the database stores."""
        end = self.end - timedelta(microseconds=1)
        return (
            self.start.astimezone(UTC).strftime(DB_TS_FMT),
            end.astimezone(UTC).strftime(DB_TS_FMT),
        )


def day_period(day: date, days: int = 1) -> Period:
    start = datetime.combine(day, time())
    return Period(start, start + timedelta(days=days))


def _month_period(year: int, month: int) -> Period:
    start = datetime(year, month, 1)
    return Period(start, datetime(year + month // 12, month % 12 + 1, 1))


def _count(text: str) -> int:
    return int(text) if text.isdigit() else _NUMBERS[text]


def _calendar_date(day: str, month: str, year: str | None, today: date) -> Period | None:
    """A written date; without a year, the most recent one that isn't in the future."""
    try:
        found = date(int(year) if year else today.year, _MONTHS.index(month[:3]) + 1, int(day))
        if not year and found > today:
            found = found.replace(year=today.year - 1)
    except ValueError:
        return None  # e.g. 31 Feb
    return day_period(found)


def _weekday(which: str | None, name: str, today: date) -> Period:
    """The latest such weekday up to today; "last" never means today."""
    back = (today.weekday() - _WEEKDAYS.index(name)) % 7
    if back == 0 and which == "last":
        back = 7
    return day_period(today - timedelta(days=back))


def _named_month(name: str, today: date) -> Period:
    month = _MONTHS.index(name[:3]) + 1
    return _month_period(today.year - (month > today.month), month)


# (pattern, what it means given the match and now), most specific first: each match is
# blanked out, so "day before yesterday" isn't read again as "yesterday".
_Rule = tuple[str, Callable[[re.Match[str], datetime], Period | None]]
_RULES: list[_Rule] = [
    (
        r"(\d{4})-(\d{2})-(\d{2})",
        lambda m, now: (
            _calendar_date(m[3], _MONTHS[int(m[2]) - 1], m[1], now.date())
            if 1 <= int(m[2]) <= 12
            else None
        ),
    ),
    (
        rf"(\d{{1,2}})(?:st|nd|rd|th)?(?: of)? {_MONTH}(?:,? (\d{{4}}))?",
        lambda m, now: _calendar_date(m[1], m[2], m[3], now.date()),
    ),
    (
        rf"{_MONTH} (\d{{1,2}})(?:st|nd|rd|th)?(?:,? (\d{{4}}))?",
        lambda m, now: _calendar_date(m[2], m[1], m[3], now.date()),
    ),
    (r"(?:the )?day before yesterday", lambda m, now: day_period(now.date() - timedelta(days=2))),
    (
        r"last night",
        lambda m, now: Period(
            datetime.combine(now.date() - timedelta(days=1), time(18)),
            datetime.combine(now.date(), time(5)),
        ),
    ),
    (r"yesterday", lambda m, now: day_period(now.date() - timedelta(days=1))),
    (r"today|tonight|this (?=morning|afternoon|evening)", lambda m, now: day_period(now.date())),
    (
        rf"(?:last|past|previous) {_COUNT} hours?",
        lambda m, now: Period(now - timedelta(hours=_count(m[1])), now),
    ),
    (r"(?:last|past) hour", lambda m, now: Period(now - timedelta(hours=1), now)),
    (
        rf"(?:last|past|previous) {_COUNT} days?",
        lambda m, now: day_period(now.date() - timedelta(days=_count(m[1]) - 1), _count(m[1])),
    ),
    (
        rf"(?:last|past|previous) {_COUNT} weeks?",
        lambda m, now: day_period(
            now.date() - timedelta(days=7 * _count(m[1]) - 1), 7 * _count(m[1])
        ),
    ),
    (rf"{_COUNT} days? ago", lambda m, now: day_period(now.date() - timedelta(days=_count(m[1])))),
    (
        r"this week|(?:my|the) week",
        lambda m, now: day_period(now.date() - timedelta(days=now.weekday()), now.weekday() + 1),
    ),
    (r"past week", lambda m, now: day_period(now.date() - timedelta(days=6), 7)),
    (
        r"(?:last|previous) week",
        lambda m, now: day_period(now.date() - timedelta(days=now.weekday() + 7), 7),
    ),
    (r"this month", lambda m, now: _month_period(now.year, now.month)),
    (r"past month", lambda m, now: day_period(now.date() - timedelta(days=29), 30)),
    (
        r"(?:last|previous) month",
        lambda m, now: _month_period(now.year - (now.month == 1), (now.month - 2) % 12 + 1),
    ),
    (
        r"(?:(last|this|on) )?(" + "|".join(_WEEKDAYS) + ")",
        lambda m, now: _weekday(m[1], m[2], now.date()),
    ),
    (rf"(?:in|during|for|since) {_MONTH}", lambda m, now: _named_month(m[1], now.date())),
]
_COMPILED = [(re.compile(rf"\b(?:{pattern})\b"), meaning) for pattern, meaning in _RULES]


def parse_period(question: str, now: datetime) -> Period | None:
    """The period a question names, or None when it names none.

    Several dates ("compare Monday and Tuesday") give the span from the first to the
    last. "since …" runs up to now. A part of the day narrows a single day.
    """
    text = " ".join(question.lower().split())
    found: list[Period] = []
    for pattern, meaning in _COMPILED:
        for match in pattern.finditer(text):
            period = meaning(match, now)
            if period is not None:
                found.append(period)
        text = pattern.sub(lambda m: " " * len(m[0]), text)
    if not found:
        return None

    start, end = min(p.start for p in found), max(p.end for p in found)
    if re.search(r"\bsince\b", question.lower()):
        end = datetime.combine(now.date(), time()) + timedelta(days=1)
    if end - start == timedelta(days=1) and start.time() == time():
        part = re.search(r"\b(morning|afternoon|evening|night|tonight)\b", question.lower())
        if part:
            first, last = _DAY_PARTS["night" if part[1] == "tonight" else part[1]]
            start, end = start + timedelta(hours=first), start + timedelta(hours=last)
    return Period(start, end) if start < now else None
