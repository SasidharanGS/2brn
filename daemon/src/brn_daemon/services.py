"""Construction and hot-swap of the AI-backed services on an :class:`AppContext`.

Lives outside ``main`` so the settings route can trigger a provider rebuild
without importing the composition root (which would reintroduce the circular
edge the context refactor removed).
"""
from __future__ import annotations

import logging

from brn_daemon.chat import ChatService
from brn_daemon.context import AppContext
from brn_daemon.llm import make_chat_fn

logger = logging.getLogger(__name__)


def rebuild_ai_clients(ctx: AppContext) -> None:
    """Rebuild the chat client from the current config and push it into every
    in-memory consumer, without restarting the daemon.

    Called after ``PUT /settings`` saves provider changes. The search model is built in,
    so it isn't affected.
    """
    new_chat_fn, new_stream_fn = make_chat_fn()
    ctx.chat_service = ChatService(
        chat_fn=new_chat_fn,
        stream_fn=new_stream_fn,
        embed_client=ctx.embed_client,
        chroma_store=ctx.chroma_store,
    )

    if ctx.inference_queue is not None:
        ctx.inference_queue.set_chat_fn(new_chat_fn)
    if ctx.journal_generator is not None:
        ctx.journal_generator.set_chat_fn(new_chat_fn)
    if ctx.blog_generator is not None:
        ctx.blog_generator.set_chat_fn(new_chat_fn)
    if ctx.plugin_orchestrator is not None:
        ctx.plugin_orchestrator.chat_fn = new_chat_fn

    logger.info("Chat client rebuilt from updated config")
