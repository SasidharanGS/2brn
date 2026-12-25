"""Citations and the sources saved with a reply (#383)."""

import json
from datetime import UTC, datetime
from unittest.mock import AsyncMock
from uuid import uuid4

import pytest
from httpx import ASGITransport, AsyncClient

from brn_daemon.chat import CITATION_RULES, ChatService
from brn_daemon.chat_citations import CitationNumbers
from brn_daemon.db import get_conn, init_db
from brn_daemon.search_index import SearchIndex
from brn_daemon.timeutil import DB_TS_FMT


def _run(chunks: list[str], entries: int = 40) -> tuple[str, list[int]]:
    numbers = CitationNumbers(entries)
    text = "".join(numbers.feed(c) for c in chunks) + numbers.finish()
    return text, numbers.cited


@pytest.mark.parametrize(
    "reply,text,cited",
    [
        ("Coded [37]. Rested [4], coded [37].", "Coded [1]. Rested [2], coded [1].", [37, 4]),
        ("Both [5, 6][7]", "Both [1][2][3]", [5, 6, 7]),
        ("Real and made up [3, 99]", "Real and made up [1]", [3]),
        ("A lot [1][2, 3][4][5] then [6]", "A lot [1][2][3] then [4]", [1, 2, 3, 6]),
        ("Not ours: [99] [0] [2026] [x] a[", "Not ours: [99] [0] [2026] [x] a[", []),
        ("- [ ] todo [", "- [ ] todo [", []),
    ],
)
def test_citations_are_renumbered_however_the_reply_is_chunked(reply, text, cited):
    assert _run([reply]) == (text, cited)
    assert _run(list(reply)) == (text, cited)
    assert _run([reply[i : i + 3] for i in range(0, len(reply), 3)]) == (text, cited)


def test_plain_text_is_not_held_back():
    numbers = CitationNumbers(3)
    assert numbers.feed("Hello wor") == "Hello wor"
    assert numbers.feed("ld [") == "ld "
    assert numbers.feed("2] ok") == "[1] ok"


@pytest.fixture
async def client(tmp_home, search_model):
    from brn_daemon.main import create_app

    await init_db()
    ts = datetime(2026, 12, 7, 9).astimezone(UTC).strftime(DB_TS_FMT)
    async with get_conn() as conn:
        for app, summary in (("Code", "Wrote the parser"), ("Slack", "Replied to the team")):
            cur = await conn.execute(
                "INSERT INTO captures (captured_at, app_name, trigger) VALUES (?, ?, 'heartbeat')",
                (ts, app),
            )
            await conn.execute(
                "INSERT INTO activities (capture_id, started_at, summary, task_category, productivity_state) "
                "VALUES (?, ?, ?, 'work', 'focused')",
                (cur.lastrowid, ts, summary),
            )
        await conn.execute("UPDATE activities SET vector_id = id")
        await conn.commit()
    search_model.vectors = {"Replied to the team": [0.8, 0.6]}  # less close than the other
    index = SearchIndex(search_model)
    await index.fill()
    await index.set_joplin_chunks({"joplin-n-0": ("Plan", "", "Ship it")})
    captured: list = []

    async def stream(messages):
        captured.append(messages)
        for chunk in ("Slack first [", "2]", ", per your plan [3]."):
            yield chunk

    app = create_app()
    app.state.context.chat_service = ChatService(AsyncMock(), stream, index)
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as c:
        c.captured = captured
        yield c


def _events(resp) -> list[dict]:
    lines = [
        line.removeprefix("data: ") for line in resp.text.splitlines() if line.startswith("data: ")
    ]
    assert lines[-1] == "[DONE]"
    return [json.loads(line) for line in lines[:-1]]


async def test_a_reply_ends_with_its_cited_sources_and_saves_them(client):
    cid = str(uuid4())
    events = _events(
        await client.post("/chat", json={"question": "what happened?", "conversation_id": cid})
    )
    assert "".join(e.get("chunk", "") for e in events) == "Slack first [1], per your plan [2]."

    evidence = events[-1]["evidence"]
    assert [(s["kind"], s["title"], s["capture_id"]) for s in evidence["sources"]] == [
        ("activity", "Slack", 2),
        ("note", "Plan", None),
    ]
    assert evidence["sources"][0]["start"] == "2026-12-07T09:00:00"
    assert evidence["period"] is None
    assert CITATION_RULES in client.captured[0][0]["content"]

    saved = (await client.get(f"/chat/conversations/{cid}")).json()["messages"]
    assert (saved[0]["sources"], saved[0]["period"]) == ([], None)
    assert saved[1]["sources"] == evidence["sources"]


async def test_the_period_searched_is_reported_and_saved(client):
    cid = str(uuid4())
    events = _events(
        await client.post(
            "/chat",
            json={
                "question": "and on 7 march 2026?",
                "conversation_id": cid,
                "date_filter": "2026-12-09",
            },
        )
    )
    expected = {"start": "2026-03-07T00:00:00", "end": "2026-03-08T00:00:00", "named": True}
    assert events[-1]["evidence"]["period"] == expected
    saved = (await client.get(f"/chat/conversations/{cid}")).json()["messages"]
    assert saved[1]["period"] == expected


async def test_what_is_being_read_is_sent_before_the_first_words(client):
    events = _events(
        await client.post(
            "/chat",
            json={"question": "what did i do on 7 dec 2026?", "conversation_id": str(uuid4())},
        )
    )
    assert events[0] == {
        "reading": {
            "entries": 2,
            "notes": 1,
            "period": {"start": "2026-12-07T00:00:00", "end": "2026-12-08T00:00:00", "named": True},
        }
    }
    assert "chunk" in events[1]


async def test_the_phone_is_not_asked_for_citations(client):
    events = _events(await client.post("/chat", json={"question": "what happened?"}))
    assert all(set(e) == {"chunk"} for e in events)
    assert CITATION_RULES not in client.captured[0][0]["content"]
