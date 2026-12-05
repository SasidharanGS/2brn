import logging
from collections.abc import AsyncIterator

logger = logging.getLogger(__name__)

DISTANCE_CUTOFF = 0.8  # cosine distance threshold; docs above this are too dissimilar to be useful

CHAT_SYSTEM_PROMPT = """You are a personal second brain assistant.
You help the user recall what they did on their computer and what they've noted in their knowledge vault.
Answer questions based ONLY on the provided context.
If context is insufficient, say so honestly.
Be concise, specific, and cite dates/apps/note sources when relevant.
Each context entry includes a precise Time field (YYYY-MM-DD HH:MM in UTC). Use these timestamps to
determine order and recency — e.g. the last activity of a day is the one with the latest time."""


def build_rag_prompt(question: str, context_chunks: list[dict], has_history: bool = False) -> str:
    if not context_chunks:
        fallback = (
            "If the conversation so far already answers it (e.g. a follow-up about your "
            "previous answer), answer from that; otherwise say honestly that there is no "
            "recorded context for this query."
            if has_history
            else "Answer honestly that there is no recorded context for this query."
        )
        return (
            f"Context: No recorded activities or notes found for this query.\n\n"
            f"User question: {question}\n\n"
            f"{fallback}"
        )
    def _fmt_timestamp(meta: dict) -> str:
        ts = meta.get("timestamp") or meta.get("date", "?")
        # Convert ISO UTC timestamp to a readable local-ish label, e.g. "2026-04-27 22:47"
        if ts and "T" in ts:
            ts = ts[:16].replace("T", " ")
        return ts

    context_text = "\n\n".join(
        f"[{i+1}] Source: {c['metadata'].get('source','activity')} | "
        f"Time: {_fmt_timestamp(c['metadata'])} | "
        f"App/Note: {c['metadata'].get('app_name') or c['metadata'].get('title','?')}"
        f"{' (' + c['metadata']['notebook'] + ')' if c['metadata'].get('notebook') else ''}"
        f"\n{c['text']}"
        for i, c in enumerate(context_chunks)
    )
    return f"Context from your activity history and notes:\n\n{context_text}\n\nUser question: {question}"


# Conversation history sent by the client is bounded server-side so a long chat can't
# blow up the prompt: at most 6 exchanges (12 messages), each truncated.
MAX_HISTORY_MESSAGES = 12
MAX_HISTORY_CHARS = 2000


def build_chat_system_prompt(active_instructions: list[str] | None, has_history: bool = False) -> str:
    """The chat system prompt plus the user's enabled Instructions, in the same
    "User-defined rules" form the classification, journal and blog prompts use."""
    prompt = CHAT_SYSTEM_PROMPT
    if has_history:
        prompt += (
            "\nEarlier messages in this conversation are also context: use them to "
            "understand follow-up questions (\"and Tuesday?\", \"shorter please\")."
        )
    if active_instructions:
        hints = "\n".join(f"- {inst}" for inst in active_instructions)
        prompt += f"\n\nUser-defined rules (follow these):\n{hints}"
    return prompt


def normalize_history(history: list[dict[str, str]] | None) -> list[dict[str, str]]:
    """Turn client-sent history into clean user→assistant pairs, newest last, bounded.

    Some local chat templates reject messages whose roles don't alternate, so: a user
    turn with no answer (its reply failed and was dropped) is superseded by the next
    question, an assistant turn with no preceding question is dropped, and an unanswered
    trailing question is dropped (the new question follows). Only user/assistant roles
    are accepted — a client can never inject a system message.
    """
    if not history:
        return []
    pairs: list[dict[str, str]] = []
    pending_question: dict[str, str] | None = None
    for turn in history:
        role = turn.get("role")
        content = (turn.get("content") or "").strip()[:MAX_HISTORY_CHARS]
        if not content:
            continue
        if role == "user":
            pending_question = {"role": "user", "content": content}
        elif role == "assistant" and pending_question is not None:
            pairs += [pending_question, {"role": "assistant", "content": content}]
            pending_question = None
    # MAX_HISTORY_MESSAGES is even, so the slice still starts on a user turn.
    return pairs[-MAX_HISTORY_MESSAGES:]


def activity_filter(date_filter: str | None, categories: list[str] | None) -> dict | None:
    """ChromaDB ``where`` filter for the activity search, or None for no filter.

    ChromaDB takes exactly one operator at the top level, so two conditions (a day
    and a category) must be combined with ``$and``: as two plain keys the query is
    rejected, and chat would answer that nothing was recorded.
    """
    conditions: list[dict] = []
    if date_filter:
        conditions.append({"date": {"$eq": date_filter}})
    if categories:
        # one category → exact match; several → any-of
        conditions.append({"task_category": {"$eq": categories[0]} if len(categories) == 1 else {"$in": categories}})
    if not conditions:
        return None
    return conditions[0] if len(conditions) == 1 else {"$and": conditions}


class ChatService:
    def __init__(self, chat_fn, stream_fn, embed_client, chroma_store):
        self._chat_fn = chat_fn
        self._stream_fn = stream_fn
        self._embed_client = embed_client
        self._store = chroma_store

    async def chat(
        self,
        question: str,
        date_filter: str | None = None,
        categories: list[str] | None = None,
        n_results: int = 10,
        instructions: list[str] | None = None,
        history: list[dict[str, str]] | None = None,
    ) -> AsyncIterator[str]:
        """Answer `question` from the user's memories (RAG), streaming chunks.

        `instructions` are the user's enabled rules (appended to the system prompt);
        `history` is the prior conversation, placed before the grounded question so
        follow-ups keep their context. Retrieval embeds the previous question together
        with the current one, so a bare follow-up ("and Tuesday?") still finds memories.

        Raises RuntimeError when the question can't be processed (the route turns that
        into an SSE ``error`` event, so clients never mistake it for an answer).
        """
        turns = normalize_history(history)
        last_question = next((t["content"] for t in reversed(turns) if t["role"] == "user"), None)
        retrieval_text = f"{last_question}\n{question}" if last_question else question

        # 1. Embed the query
        try:
            query_embedding = await self._embed_client.embed(retrieval_text)
        except Exception as exc:
            logger.exception("Failed to embed query")
            raise RuntimeError("Sorry, I couldn't process your question right now.") from exc

        # 2. Build ChromaDB where filter for activity memories
        where = activity_filter(date_filter, categories)

        # 3. Semantic search in activity_memories
        try:
            results = await self._store.query(
                embedding=query_embedding,
                n_results=n_results,
                where=where,
            )
        except Exception:
            logger.exception("ChromaDB activity query failed")
            results = {"documents": [[]], "metadatas": [[]]}

        # 4. Also search note_memories
        try:
            note_results = await self._store.query_notes(
                embedding=query_embedding,
                n_results=5,
            )
        except Exception:
            logger.exception("ChromaDB note query failed")
            note_results = {"documents": [[]], "metadatas": [[]]}

        # 5. Build context chunks from both sources, applying distance cutoff
        context_chunks = []
        docs = results.get("documents", [[]])[0]
        metas = results.get("metadatas", [[]])[0]
        distances = results.get("distances", [[]])[0]
        for doc, meta, dist in zip(docs, metas, distances):
            if dist <= DISTANCE_CUTOFF:
                context_chunks.append({"text": doc, "metadata": meta})

        note_docs = note_results.get("documents", [[]])[0]
        note_metas = note_results.get("metadatas", [[]])[0]
        note_distances = note_results.get("distances", [[]])[0]
        for doc, meta, dist in zip(note_docs, note_metas, note_distances):
            if dist <= DISTANCE_CUTOFF:
                context_chunks.append({"text": doc, "metadata": meta})

        # 6. Build and stream RAG response
        user_prompt = build_rag_prompt(question, context_chunks, has_history=bool(turns))
        messages = [
            {"role": "system", "content": build_chat_system_prompt(instructions, has_history=bool(turns))},
            *turns,
            {"role": "user", "content": user_prompt},
        ]
        async for chunk in self._stream_fn(messages):
            yield chunk
