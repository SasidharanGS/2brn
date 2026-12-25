"""Saved chat conversations (#373): POST /chat persistence and /chat/conversations."""

import asyncio
import json
import uuid
from unittest.mock import AsyncMock, MagicMock

import aiosqlite
import pytest
from httpx import ASGITransport, AsyncClient

from brn_daemon import repository
from brn_daemon.chat import ChatService
from brn_daemon.db import SCHEMA_VERSION, get_db_path, init_db


def _service(stream_fn) -> ChatService:
    index = MagicMock()
    index.search = AsyncMock(return_value=[])
    return ChatService(chat_fn=AsyncMock(), stream_fn=stream_fn, search_index=index)


async def _answer(messages):
    for chunk in ["Mostly ", "focused."]:
        yield chunk


async def _fails(messages):
    raise RuntimeError("Sorry, the model is offline.")
    yield ""  # pragma: no cover - makes this an async generator


@pytest.fixture
async def make_client(tmp_home):
    from brn_daemon.main import create_app

    await init_db()

    def factory(stream_fn=_answer):
        app = create_app()
        app.state.context.chat_service = _service(stream_fn)
        return AsyncClient(transport=ASGITransport(app=app), base_url="http://test")

    return factory


def _events(text: str) -> list[dict]:
    return [
        json.loads(line[6:])
        for line in text.splitlines()
        if line.startswith("data: ") and line[6:] != "[DONE]"
    ]


async def test_fresh_db_has_the_chat_tables(tmp_home):
    await init_db()
    async with aiosqlite.connect(get_db_path()) as conn:
        cur = await conn.execute(
            "SELECT name FROM sqlite_master WHERE type='table' AND name LIKE 'chat_%' ORDER BY name"
        )
        assert [r[0] for r in await cur.fetchall()] == ["chat_conversations", "chat_messages"]
        assert (await (await conn.execute("PRAGMA user_version")).fetchone())[0] == SCHEMA_VERSION


async def test_chat_saves_question_and_reply(make_client):
    cid = str(uuid.uuid4())
    async with make_client() as client:
        resp = await client.post(
            "/chat", json={"question": "how focused was i?", "conversation_id": cid}
        )
        assert "".join(e.get("chunk", "") for e in _events(resp.text)) == "Mostly focused."

        listed = (await client.get("/chat/conversations")).json()
        assert [(c["id"], c["title"], c["message_count"], c["preview"]) for c in listed] == [
            (cid, "how focused was i?", 2, "Mostly focused.")
        ]
        conv = (await client.get(f"/chat/conversations/{cid}")).json()
        assert [(m["role"], m["content"], m["error"]) for m in conv["messages"]] == [
            ("user", "how focused was i?", False),
            ("assistant", "Mostly focused.", False),
        ]


async def test_follow_up_appends_to_the_same_conversation(make_client):
    cid = str(uuid.uuid4())
    async with make_client() as client:
        await client.post("/chat", json={"question": "first", "conversation_id": cid})
        await client.post("/chat", json={"question": "and then?", "conversation_id": cid})
        conv = (await client.get(f"/chat/conversations/{cid}")).json()
    assert conv["title"] == "first"
    assert [m["content"] for m in conv["messages"]] == [
        "first",
        "Mostly focused.",
        "and then?",
        "Mostly focused.",
    ]


async def test_failed_reply_is_saved_as_an_error(make_client):
    cid = str(uuid.uuid4())
    async with make_client(_fails) as client:
        resp = await client.post("/chat", json={"question": "hello?", "conversation_id": cid})
        assert _events(resp.text)[1:] == [{"error": "Sorry, the model is offline."}]
        conv = (await client.get(f"/chat/conversations/{cid}")).json()
        listed = (await client.get("/chat/conversations")).json()
    assert [(m["role"], m["error"]) for m in conv["messages"]] == [
        ("user", False),
        ("assistant", True),
    ]
    # An error reply never becomes the preview; the question does.
    assert listed[0]["preview"] == "hello?"


async def test_chat_without_a_conversation_id_saves_nothing(make_client):
    async with make_client() as client:
        await client.post("/chat", json={"question": "from the phone"})
        assert (await client.get("/chat/conversations")).json() == []


async def test_reply_cut_off_by_a_disconnect_is_kept(make_client):
    """When the client hangs up mid-answer, the partial reply is saved as cut off."""
    from brn_daemon.routes import chat_routes

    gate = asyncio.Event()

    async def slow(messages):
        yield "Half an "
        await gate.wait()  # never set: the client leaves first
        yield "answer"

    cid = str(uuid.uuid4())
    async with make_client(slow) as client:
        app = client._transport.app  # type: ignore[attr-defined]
        body = chat_routes.ChatRequest(question="long one?", conversation_id=uuid.UUID(cid))
        response = await chat_routes.chat_endpoint(body, app.state.context)
        stream = response.body_iterator
        assert "reading" in await stream.__anext__()
        assert "Half an " in await stream.__anext__()
        task = asyncio.ensure_future(stream.__anext__())
        await asyncio.sleep(0)
        task.cancel()
        with pytest.raises((asyncio.CancelledError, StopAsyncIteration)):
            await task
        await asyncio.gather(*chat_routes._background_saves)

        conv = await repository.get_chat_conversation(cid)
    assert [(m["role"], m["content"], m["error"]) for m in conv["messages"]] == [
        ("user", "long one?", False),
        ("assistant", "Half an ", True),
    ]


async def test_delete_conversation(make_client):
    cid = str(uuid.uuid4())
    async with make_client() as client:
        await client.post("/chat", json={"question": "q", "conversation_id": cid})
        assert (await client.delete(f"/chat/conversations/{cid}")).status_code == 200
        assert (await client.get(f"/chat/conversations/{cid}")).status_code == 404
        assert (await client.delete(f"/chat/conversations/{cid}")).status_code == 404
    async with aiosqlite.connect(get_db_path()) as conn:
        assert (await (await conn.execute("SELECT COUNT(*) FROM chat_messages")).fetchone())[0] == 0


async def test_bad_conversation_id_is_rejected(make_client):
    async with make_client() as client:
        assert (
            await client.post("/chat", json={"question": "q", "conversation_id": "../x"})
        ).status_code == 422
        assert (await client.get("/chat/conversations/not-a-uuid")).status_code == 422


def test_long_titles_are_cut_at_a_word():
    title = repository._chat_title("word " * 40)
    assert title.endswith("…") and len(title) <= repository.CHAT_TITLE_CHARS + 1
    assert repository._chat_title("  two\n lines ") == "two lines"


def test_conversation_routes_are_desktop_only():
    from brn_daemon.auth import device_may_call

    assert device_may_call("POST", "/chat")
    assert not device_may_call("GET", "/chat/conversations")
    assert not device_may_call("DELETE", f"/chat/conversations/{uuid.uuid4()}")


async def test_regenerate_replaces_the_last_reply_only(make_client):
    cid = str(uuid.uuid4())
    replies = iter(["one", "two", "better two"])

    async def stream(messages):
        yield next(replies)

    async with make_client(stream) as client:
        await client.post("/chat", json={"question": "q1", "conversation_id": cid})
        await client.post("/chat", json={"question": "q2", "conversation_id": cid})
        await client.post(
            "/chat", json={"question": "q2", "conversation_id": cid, "regenerate": True}
        )
        conv = (await client.get(f"/chat/conversations/{cid}")).json()
    assert [m["content"] for m in conv["messages"]] == ["q1", "one", "q2", "better two"]


async def test_a_stopped_reply_saved_late_does_not_follow_its_replacement(make_client):
    """Stop, then Regenerate before the daemon notices the first client left."""
    from brn_daemon.routes import chat_routes

    cid = uuid.uuid4()

    async def slow(messages):
        yield "Half an "
        await asyncio.Event().wait()

    async with make_client(slow) as client:
        ctx = client._transport.app.state.context
        first = await chat_routes.chat_endpoint(
            chat_routes.ChatRequest(question="q", conversation_id=cid), ctx
        )
        assert "reading" in await first.body_iterator.__anext__()
        assert "Half an " in await first.body_iterator.__anext__()

        ctx.chat_service = _service(_answer)
        await client.post(
            "/chat", json={"question": "q", "conversation_id": str(cid), "regenerate": True}
        )
        await first.body_iterator.aclose()  # only now does the stopped request end
        await asyncio.gather(*chat_routes._background_saves)
        conv = await repository.get_chat_conversation(str(cid))
    assert [m["content"] for m in conv["messages"]] == ["q", "Mostly focused."]
    assert str(cid) not in chat_routes._answering


async def test_a_reply_stopped_between_chunks_is_kept(make_client):
    from brn_daemon.routes import chat_routes

    cid = uuid.uuid4()
    async with make_client(_answer) as client:
        response = await chat_routes.chat_endpoint(
            chat_routes.ChatRequest(question="q", conversation_id=cid),
            client._transport.app.state.context,
        )
        assert "reading" in await response.body_iterator.__anext__()
        assert "Mostly " in await response.body_iterator.__anext__()
        await response.body_iterator.aclose()
        await asyncio.gather(*chat_routes._background_saves)
        conv = await repository.get_chat_conversation(str(cid))
    assert [(m["content"], m["error"]) for m in conv["messages"]] == [
        ("q", False),
        ("Mostly ", True),
    ]


async def test_rename_keeps_the_order_and_survives_new_questions(make_client):
    older, newer = str(uuid.uuid4()), str(uuid.uuid4())
    async with make_client() as client:
        await client.post("/chat", json={"question": "old", "conversation_id": older})
        await client.post("/chat", json={"question": "new", "conversation_id": newer})
        resp = await client.patch(
            f"/chat/conversations/{older}", json={"title": "  Release\n notes "}
        )
        assert resp.status_code == 200
        listed = (await client.get("/chat/conversations")).json()
        assert [c["title"] for c in listed] == ["new", "Release notes"]

        await client.post("/chat", json={"question": "more", "conversation_id": older})
        listed = (await client.get("/chat/conversations")).json()
        assert [c["title"] for c in listed] == ["Release notes", "new"]

        for title in ("   ", "x" * 201):
            assert (
                await client.patch(f"/chat/conversations/{older}", json={"title": title})
            ).status_code == 422
        assert (
            await client.patch(f"/chat/conversations/{uuid.uuid4()}", json={"title": "x"})
        ).status_code == 404


async def test_export_has_every_conversation(make_client, tmp_path):
    from zipfile import ZipFile

    from brn_daemon.user_data import build_export_zip

    ids = [str(uuid.uuid4()) for _ in range(3)]
    source = {"title": "Code", "start": "2026-12-05T09:12:00", "text": "Wrote the\nparser"}
    await repository.add_chat_message(ids[0], "user", "What/did: I do?")
    await repository.add_chat_message(ids[0], "assistant", "You coded [1].", sources=[source])
    await repository.add_chat_message(ids[1], "user", "What/did: I do?")
    await repository.add_chat_message(ids[1], "assistant", "", error=True)
    await repository.add_chat_message(ids[2], "user", "???")

    await build_export_zip(tmp_path / "out.zip", include_screenshots=False, screenshot_key=None)
    with ZipFile(tmp_path / "out.zip") as zf:
        chats = {
            n.removeprefix("chats/"): zf.read(n).decode()
            for n in zf.namelist()
            if n.startswith("chats/")
        }
    assert len(chats) == 3
    assert not any(set(name) & set('/\\:?*"<>| ') for name in chats)
    by_id = {
        cid: next(text for name, text in chats.items() if name.endswith(f"-{cid[:8]}.md"))
        for cid in ids
    }
    assert by_id[ids[0]].startswith("# What/did: I do?\n")
    assert by_id[ids[0]].endswith(
        "## You\n\nWhat/did: I do?\n\n## 2brn\n\nYou coded [1].\n\n"
        "Sources:\n\n1. Code, 2026-12-05 09:12: Wrote the parser\n"
    )
    assert "_No reply_" in by_id[ids[1]] and "stopped" in by_id[ids[1]]


def test_previews_are_plain_text():
    reply = "## Your day\n\nYou were **focused** [1][2].\n\n- Ran `pytest` [3]\n1. Rested"
    assert repository._chat_preview(reply) == "Your day You were focused. Ran pytest Rested"
