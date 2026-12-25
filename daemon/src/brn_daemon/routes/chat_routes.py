import asyncio
import json
import logging
from collections.abc import Coroutine
from datetime import date, datetime
from typing import Any, Literal
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field, field_validator

from brn_daemon import repository
from brn_daemon.chat import MAX_HISTORY_CHARS
from brn_daemon.chat_citations import CitationNumbers
from brn_daemon.chat_context import Entry
from brn_daemon.chat_dates import Period, day_period, parse_period
from brn_daemon.content_generator import load_active_instruction_bodies
from brn_daemon.context import AppContext, get_context
from brn_daemon.llm import describe_error
from brn_daemon.shutdown import end_on_shutdown

logger = logging.getLogger(__name__)

router = APIRouter()

# Saves started after the client hung up. A cancelled request can't await anything
# more, so the cut-off reply is written by a task of its own; keeping a reference
# stops it being garbage-collected before it finishes.
_background_saves: set[asyncio.Task] = set()

# The request now answering each conversation. A stopped answer is saved a moment after
# its client hangs up; if a newer request got there first, that late save is dropped, or
# it would land after (or duplicate) the new answer.
_answering: dict[str, object] = {}


def _save_in_background(coro: Coroutine[Any, Any, None]) -> None:
    task = asyncio.get_running_loop().create_task(coro)
    _background_saves.add(task)
    task.add_done_callback(_background_saves.discard)


class ChatTurn(BaseModel):
    role: Literal["user", "assistant"]
    # The service keeps only MAX_HISTORY_CHARS per turn (the UI trims too); this just
    # bounds what a client can make the daemon parse.
    content: str = Field(max_length=MAX_HISTORY_CHARS * 4)


class ChatRequest(BaseModel):
    question: str
    # The calendar's day. Dates named in the question come first (see _choose_period).
    date_filter: date | None = None
    # multi-select category scope; category_filter (singular) kept for back-compat
    category_filters: list[str] | None = None
    category_filter: str | None = None
    # Prior turns of the visible conversation (optional; older clients omit it). The
    # service keeps only the most recent ones; this cap just bounds the request body.
    history: list[ChatTurn] | None = Field(default=None, max_length=50)
    # When set, the question and its reply are saved to this conversation (created on
    # its first question). Clients that omit it (the phone) get nothing saved.
    conversation_id: UUID | None = None
    # Answer the conversation's latest question again, replacing its reply. `question`
    # is that question, and `history` the turns before it.
    regenerate: bool = False


async def _choose_period(
    question: str, calendar_day: date | None, conversation_id: str | None
) -> tuple[Period | None, bool]:
    """``(period, named)``: the dates to answer from, and whether a question named them.

    The question's own dates win; then those a question named earlier in the exchange, so
    "shorter please" stays on the same days; then the calendar's day. None is every date.
    """
    period = parse_period(question, datetime.now())
    if period is not None:
        return period, True
    if conversation_id is not None:
        last = await repository.last_reply_period(conversation_id)
        if last and last["named"]:
            return Period(
                datetime.fromisoformat(last["start"]), datetime.fromisoformat(last["end"])
            ), True
    return (day_period(calendar_day), False) if calendar_day else (None, False)


@router.post("/chat")
async def chat_endpoint(body: ChatRequest, ctx: AppContext = Depends(get_context)):
    service = ctx.chat_service
    conversation_id = str(body.conversation_id) if body.conversation_id else None

    period, named = await _choose_period(body.question, body.date_filter, conversation_id)
    period_record = (
        {
            "start": period.start.isoformat(),
            "end": period.end.isoformat(),
            "named": named,
        }
        if period
        else None
    )

    async def save_reply(content: str, error: bool, sources: list[dict] | None = None) -> None:
        if conversation_id is None or _answering.get(conversation_id) is not request_token:
            return
        del _answering[conversation_id]
        try:
            await repository.add_chat_message(
                conversation_id,
                "assistant",
                content,
                error=error,
                period=period_record,
                sources=sources,
            )
        except Exception:
            logger.exception("Could not save the chat reply")

    request_token = object()
    if conversation_id is not None:
        _answering[conversation_id] = request_token
    # The question is saved before anything streams, so it is kept even if the reply fails.
    if conversation_id is not None and body.regenerate:
        await repository.drop_last_reply(conversation_id)
    elif conversation_id is not None:
        await repository.add_chat_message(conversation_id, "user", body.question)

    if not service:

        async def error_stream():
            await save_reply("Chat service unavailable.", error=True)
            yield "data: " + json.dumps({"error": "Chat service unavailable."}) + "\n\n"
            yield "data: [DONE]\n\n"

        return StreamingResponse(error_stream(), media_type="text/event-stream")

    categories = body.category_filters or ([body.category_filter] if body.category_filter else None)
    # Same enabled Instructions the classification / journal / blog prompts follow.
    instructions = await load_active_instruction_bodies()
    history = [turn.model_dump() for turn in body.history] if body.history else None

    async def event_stream():
        reply: list[str] = []
        entries: list[Entry] = []
        citations = CitationNumbers(0)

        def sources() -> list[dict]:
            return [entries[n - 1].as_source() for n in citations.cited]

        try:
            prepared = await service.prepare(
                question=body.question,
                period=period,
                categories=categories,
                instructions=instructions,
                history=history,
                # A client that saves no conversation (the phone) can't show sources.
                cite=conversation_id is not None,
            )
            entries = prepared.entries
            citations = CitationNumbers(len(entries) if conversation_id is not None else 0)
            if conversation_id is not None:
                # A local model reads for many seconds before its first word.
                notes = sum(e.kind == "note" for e in entries)
                reading = {"entries": len(entries) - notes, "notes": notes, "period": period_record}
                yield "data: " + json.dumps({"reading": reading}) + "\n\n"
            async for chunk in service.stream(prepared):
                text = citations.feed(chunk)
                if text:
                    reply.append(text)
                    yield "data: " + json.dumps({"chunk": text}) + "\n\n"
            rest = citations.finish()
            if rest:
                reply.append(rest)
                yield "data: " + json.dumps({"chunk": rest}) + "\n\n"
        except (asyncio.CancelledError, GeneratorExit):
            # The user stopped the answer, or the client went away: keep what arrived,
            # marked as cut off. (GeneratorExit when that happens between two chunks.)
            logger.debug("Chat SSE client disconnected")
            if conversation_id is not None:
                _save_in_background(save_reply("".join(reply), error=True, sources=sources()))
            return
        except RuntimeError as exc:
            logger.error("Chat stream error: %s", describe_error(exc))
            await save_reply(str(exc), error=True)
            yield "data: " + json.dumps({"error": str(exc)}) + "\n\n"
            yield "data: [DONE]\n\n"
            return
        except Exception as exc:
            logger.error("Chat stream error: %s", describe_error(exc))
            await save_reply(f"Error: {exc}", error=True)
            yield "data: " + json.dumps({"error": f"Error: {exc}"}) + "\n\n"
            yield "data: [DONE]\n\n"
            return
        await save_reply("".join(reply), error=False, sources=sources())
        if conversation_id is not None:
            yield (
                "data: "
                + json.dumps({"evidence": {"sources": sources(), "period": period_record}})
                + "\n\n"
            )
        yield "data: [DONE]\n\n"

    return StreamingResponse(end_on_shutdown(event_stream()), media_type="text/event-stream")


# ── Saved conversations (desktop only: not in auth.DEVICE_ROUTES) ─────────────


class ChatConversationSummary(BaseModel):
    id: str
    title: str
    created_at: str
    updated_at: str
    message_count: int
    preview: str


class ChatPeriod(BaseModel):
    """The dates a reply was answered from, in local time; ``end`` is exclusive."""

    start: datetime
    end: datetime
    named: bool  # chosen by a question rather than the calendar


class ChatSource(BaseModel):
    """An entry a reply cited; its position in the list is its number in the text."""

    kind: Literal["activity", "note"]
    title: str
    text: str
    detail: str
    start: datetime | None
    end: datetime | None
    capture_id: int | None  # its screenshot: GET /captures/{id}/image (404 once purged)


class ChatStoredMessage(BaseModel):
    id: int
    role: Literal["user", "assistant"]
    content: str
    error: bool
    created_at: str
    period: ChatPeriod | None
    sources: list[ChatSource]


class ChatConversation(BaseModel):
    id: str
    title: str
    created_at: str
    updated_at: str
    messages: list[ChatStoredMessage]


@router.get("/chat/conversations", response_model=list[ChatConversationSummary])
async def list_conversations():
    return await repository.list_chat_conversations()


@router.get("/chat/conversations/{conversation_id}", response_model=ChatConversation)
async def get_conversation(conversation_id: UUID):
    conv = await repository.get_chat_conversation(str(conversation_id))
    if conv is None:
        raise HTTPException(404, "No such conversation")
    return conv


class ChatRename(BaseModel):
    title: str = Field(max_length=200)

    @field_validator("title")
    @classmethod
    def _one_line(cls, value: str) -> str:
        value = " ".join(value.split())
        if not value:
            raise ValueError("The title can't be blank")
        return value


@router.patch("/chat/conversations/{conversation_id}")
async def rename_conversation(conversation_id: UUID, body: ChatRename):
    if not await repository.rename_chat_conversation(str(conversation_id), body.title):
        raise HTTPException(404, "No such conversation")
    return {"ok": True}


@router.delete("/chat/conversations/{conversation_id}")
async def delete_conversation(conversation_id: UUID):
    if not await repository.delete_chat_conversation(str(conversation_id)):
        raise HTTPException(404, "No such conversation")
    return {"ok": True}
