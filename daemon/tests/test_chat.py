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
        [Entry("activity", "Code", "Fixed a bug", start=datetime(2026, 12, 22, 9, 5),
               end=datetime(2026, 12, 22, 9, 40), detail="work, focused"),
         Entry("note", "Plan", "Ship it", detail="Work notebook")],
        now=NOW, period=day_period(date(2026, 12, 22)), totals="Focused share: 67.3%",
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
    assert "no recorded context" not in build_rag_prompt("how focused?", [], now=NOW, totals="Focused share: 5%")


async def test_chat_service_streams_answer(tmp_home):
    from brn_daemon.db import init_db
    await init_db()

    mock_embed_client = MagicMock()
    mock_embed_client.embed_query = AsyncMock(return_value=[0.1] * 384)

    mock_chroma = MagicMock()
    mock_chroma.query_notes = AsyncMock(return_value={"documents": [[]], "metadatas": [[]], "distances": [[]]})
    mock_chroma.query = AsyncMock(return_value={
        "ids": [["activity-1"]],
        "documents": [["coding in Python"]],
        "metadatas": [[{"date": "2026-04-12", "app_name": "Code", "task_category": "work",
                        "productivity_state": "focused", "tags": "coding", "timestamp": "2026-04-12T10:00:00"}]],
        "distances": [[0.1]],
    })

    chunks_seen = []
    async def fake_stream(messages):
        for chunk in ["Here ", "is ", "your ", "answer."]:
            chunks_seen.append(chunk)
            yield chunk

    service = ChatService(chat_fn=AsyncMock(), stream_fn=fake_stream, embed_client=mock_embed_client, chroma_store=mock_chroma)
    collected = []
    async for chunk in _ask(service, "What was I doing?"):
        collected.append(chunk)

    assert "".join(collected) == "Here is your answer."
    mock_chroma.query.assert_called_once()


async def test_rag_distance_cutoff_filters_high_distance_docs():
    """Documents with distance > DISTANCE_CUTOFF must be excluded from context."""
    from brn_daemon.chat import ChatService, DISTANCE_CUTOFF

    async def fake_embed(text):
        return [0.1] * 384

    async def fake_stream(messages):
        # Capture the prompt to inspect context chunks
        user_msg = messages[-1]["content"]
        yield "response"
        fake_stream.last_prompt = user_msg

    fake_stream.last_prompt = ""

    fake_store = MagicMock()
    # Activity results: one close doc (distance 0.3) and one far doc (distance 0.95)
    fake_store.query = AsyncMock(return_value={
        "documents": [["close doc", "far doc"]],
        "metadatas": [[
            {"source": "activity", "timestamp": "2026-05-28T10:00:00", "app_name": "Safari", "date": "2026-05-28"},
            {"source": "activity", "timestamp": "2026-05-28T11:00:00", "app_name": "Finder", "date": "2026-05-28"},
        ]],
        "distances": [[0.3, 0.95]],
    })
    fake_store.query_notes = AsyncMock(return_value={
        "documents": [[]], "metadatas": [[]], "distances": [[]]
    })

    embed_client = MagicMock()
    embed_client.embed_query = fake_embed

    svc = ChatService(
        chat_fn=MagicMock(),
        stream_fn=fake_stream,
        embed_client=embed_client,
        chroma_store=fake_store,
    )

    chunks = []
    async for chunk in _ask(svc, "what did I do?"):
        chunks.append(chunk)

    assert DISTANCE_CUTOFF < 0.95  # sanity
    assert "far doc" not in fake_stream.last_prompt
    assert "close doc" in fake_stream.last_prompt
