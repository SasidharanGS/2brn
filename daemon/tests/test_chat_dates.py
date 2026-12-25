"""Dates named in a chat question (#382)."""

from datetime import datetime

import pytest

from brn_daemon.chat_dates import parse_period

NOW = datetime(2026, 12, 24, 13, 20)  # a Thursday


@pytest.mark.parametrize(
    "question,start,end",
    [
        ("how focused was i today?", "2026-12-24T00", "2026-12-25T00"),
        ("What did I do YESTERDAY?", "2026-12-23T00", "2026-12-24T00"),
        ("and the day before yesterday?", "2026-12-22T00", "2026-12-23T00"),
        ("what did i work on this morning?", "2026-12-24T00", "2026-12-24T12"),
        ("yesterday afternoon", "2026-12-23T12", "2026-12-23T17"),
        ("what was i watching last night", "2026-12-23T18", "2026-12-24T05"),
        ("what about tuesday?", "2026-12-22T00", "2026-12-23T00"),
        ("what did i do on thursday", "2026-12-24T00", "2026-12-25T00"),
        ("last thursday", "2026-12-17T00", "2026-12-18T00"),
        ("friday evening", "2026-12-18T17", "2026-12-19T00"),
        ("summarise my week", "2026-12-21T00", "2026-12-25T00"),
        ("last week", "2026-12-14T00", "2026-12-21T00"),
        ("over the past week", "2026-12-18T00", "2026-12-25T00"),
        ("the last 3 days", "2026-12-22T00", "2026-12-25T00"),
        ("past two weeks", "2026-12-11T00", "2026-12-25T00"),
        ("3 days ago", "2026-12-21T00", "2026-12-22T00"),
        ("in the last 2 hours", "2026-12-24T11:20", "2026-12-24T13:20"),
        ("this month", "2026-12-01T00", "2027-01-01T00"),
        ("last month", "2026-11-01T00", "2026-12-01T00"),
        ("what did i ship in november", "2026-11-01T00", "2026-12-01T00"),
        ("5 dec", "2026-12-05T00", "2026-12-06T00"),
        ("on december 5th", "2026-12-05T00", "2026-12-06T00"),
        ("30 dec", "2025-12-30T00", "2025-12-31T00"),  # not in the future: last year's
        ("5 March 2026", "2026-03-05T00", "2026-03-06T00"),
        ("2026-12-05", "2026-12-05T00", "2026-12-06T00"),
        ("compare monday and wednesday", "2026-12-21T00", "2026-12-24T00"),
        ("since monday", "2026-12-21T00", "2026-12-25T00"),
    ],
)
def test_named_dates(question, start, end):
    period = parse_period(question, NOW)
    assert period is not None
    assert (period.start, period.end) == (
        datetime.fromisoformat(start),
        datetime.fromisoformat(end),
    )


@pytest.mark.parametrize(
    "question",
    [
        "what am i working on?",
        "shorter please",
        "summarise my day so far",
        "31 feb",
        "2026-13-45",
        "how may i improve?",
        "notes about the march release",
        "2027-05-01",
    ],
)
def test_questions_that_name_no_past_date(question):
    assert parse_period(question, NOW) is None


def test_last_month_in_january_is_last_december():
    period = parse_period("last month", datetime(2027, 1, 10, 9))
    assert (
        period is not None
        and period.days()[0] == "2026-12-01"
        and period.days()[-1] == "2026-12-31"
    )


def test_a_night_touches_both_days():
    period = parse_period("last night", NOW)
    assert period is not None and period.days() == ["2026-12-23", "2026-12-24"]
