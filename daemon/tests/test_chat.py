from datetime import date, datetime
from unittest.mock import AsyncMock, MagicMock

from brn_daemon.chat import ChatService, build_rag_prompt
from brn_daemon.chat_context import Entry
from brn_daemon.chat_dates import day_period

NOW = datetime(2026, 12, 24, 13, 20)


async def _ask(svc, question, **kwargs):
    """Prepare and stream a question, as the route does."""
    async for chunk in svc.stream(await svc.prepare(question, **kwargs)):
        yield chunk


def test_build_rag_prompt_numbers_the_evidence_and_says_when_it_is():
    prompt = build_rag_prompt(
        "What was I working on last Tuesday?",
        [
            Entry(
                "activity",
                "Code",
                "Fixed a bug",
                start=datetime(2026, 12, 22, 9, 5),
                end=datetime(2026, 12, 22, 9, 40),
                detail="work, focused",
            ),
            Entry("note", "Plan", "Ship it", detail="Work notebook"),
        ],
        now=NOW,
        period=day_period(date(2026, 12, 22)),
        totals="Focused share: 67.3%",
    )
    assert "Now: Thursday 2026-12-24 13:20" in prompt
    assert "Period searched: 2026-12-22\n" in prompt
    assert "[1] activity | 2026-12-22 09:05–09:40 | Code (work, focused)\nFixed a bug" in prompt
    assert "[2] note | undated | Plan (Work notebook)\nShip it" in prompt
    assert "Focused share: 67.3%" in prompt
    assert "UTC" not in prompt
    assert prompt.endswith("User question: What was I working on last Tuesday?")


def test_build_rag_prompt_no_context():
    prompt = build_rag_prompt("What did I do today?", [], now=NOW)
    assert "What did I do today?" in prompt
    assert "no recorded context" in prompt


def test_totals_alone_are_context():
    assert "no recorded context" not in build_rag_prompt(
        "how focused?", [], now=NOW, totals="Focused share: 5%"
    )


async def test_chat_service_streams_answer():
    search_index = MagicMock()
    search_index.search = AsyncMock(return_value=[Entry("activity", "Code", "coding in Python")])

    chunks_seen = []

    async def fake_stream(messages):
        for chunk in ["Here ", "is ", "your ", "answer."]:
            chunks_seen.append(chunk)
            yield chunk

    service = ChatService(chat_fn=AsyncMock(), stream_fn=fake_stream, search_index=search_index)
    collected = []
    async for chunk in _ask(service, "What was I doing?"):
        collected.append(chunk)

    assert "".join(collected) == "Here is your answer."
    search_index.search.assert_awaited_once()
