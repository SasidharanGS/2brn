import asyncio
import json
import logging
from typing import Literal

from fastapi import APIRouter, Depends
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field

from brn_daemon.chat import MAX_HISTORY_CHARS
from brn_daemon.content_generator import load_active_instruction_bodies
from brn_daemon.context import AppContext, get_context

logger = logging.getLogger(__name__)

router = APIRouter()


class ChatTurn(BaseModel):
    role: Literal["user", "assistant"]
    # The service keeps only MAX_HISTORY_CHARS per turn (the UI trims too); this just
    # bounds what a client can make the daemon parse.
    content: str = Field(max_length=MAX_HISTORY_CHARS * 4)


class ChatRequest(BaseModel):
    question: str
    date_filter: str | None = None
    # multi-select category scope; category_filter (singular) kept for back-compat
    category_filters: list[str] | None = None
    category_filter: str | None = None
    # Prior turns of the visible conversation (optional; older clients omit it). The
    # service keeps only the most recent ones; this cap just bounds the request body.
    history: list[ChatTurn] | None = Field(default=None, max_length=50)

@router.post("/chat")
async def chat_endpoint(body: ChatRequest, ctx: AppContext = Depends(get_context)):
    service = ctx.chat_service
    if not service:
        async def error_stream():
            yield "data: " + json.dumps({"error": "Chat service unavailable."}) + "\n\n"
            yield "data: [DONE]\n\n"
        return StreamingResponse(error_stream(), media_type="text/event-stream")

    categories = body.category_filters or ([body.category_filter] if body.category_filter else None)
    # Same enabled Instructions the classification / journal / blog prompts follow.
    instructions = await load_active_instruction_bodies()
    history = [turn.model_dump() for turn in body.history] if body.history else None

    async def event_stream():
        try:
            async for chunk in service.chat(
                question=body.question,
                date_filter=body.date_filter,
                categories=categories,
                instructions=instructions,
                history=history,
            ):
                yield "data: " + json.dumps({"chunk": chunk}) + "\n\n"
            yield "data: [DONE]\n\n"
        except asyncio.CancelledError:
            logger.debug("Chat SSE client disconnected")
            return
        except RuntimeError as exc:
            logger.exception("Chat stream error")
            yield "data: " + json.dumps({"error": str(exc)}) + "\n\n"
            yield "data: [DONE]\n\n"
        except Exception as exc:
            logger.exception("Chat stream error")
            yield "data: " + json.dumps({"error": f"Error: {exc}"}) + "\n\n"
            yield "data: [DONE]\n\n"

    return StreamingResponse(event_stream(), media_type="text/event-stream")
