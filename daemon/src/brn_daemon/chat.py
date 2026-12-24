import logging
from collections.abc import AsyncIterator
from dataclasses import dataclass
from datetime import datetime

from brn_daemon.capture_policy import OWN_APP_NAME
from brn_daemon.chat_citations import strip_citations
from brn_daemon.chat_context import Entry, describe_period
from brn_daemon.chat_dates import Period
from brn_daemon.repository import capture_ids_for_activities
from brn_daemon.timeutil import utc_to_local

logger = logging.getLogger(__name__)

# Cosine distance beyond which a search result is unrelated. Belongs to the search model:
# measured on real activity, 95% of answers were within 0.35 and the furthest was at 0.51.
DISTANCE_CUTOFF = 0.5
MAX_SEARCH_RESULTS = 10

CHAT_SYSTEM_PROMPT = """You are a personal second brain assistant.
You help the user recall what they did on their computer and what they've noted in their knowledge vault.
Answer questions based ONLY on the provided context.
If context is insufficient, say so honestly.
Be concise, specific, and cite dates/apps/note sources when relevant.
Entry times are the user's local time (YYYY-MM-DD HH:MM). Use them to determine order and
recency, and quote them as they are.
When totals for the period are given, use them for any "how much", "how long" or "how focused"
question: they cover the whole period, while the entries are only a selection from it."""


CITATION_RULES = """
Cite the numbered entries you relied on, right after the statement they support, like [3] or
[3][7]: the one to three that support it best, however many do. A statement that comes from
the totals needs no citation. Don't list the citations again at the end."""


def build_rag_prompt(
    question: str,
    entries: list[Entry],
    *,
    now: datetime,
    period: Period | None = None,
    totals: str = "",
    has_history: bool = False,
) -> str:
    """The grounded question: when it is, what was searched, the evidence, the question."""
    parts = [f"Now: {now:%A %Y-%m-%d %H:%M}"]
    if period is not None:
        days = period.days()
        hours = "" if period.end.time() == period.start.time() else f", {period.start:%H:%M}–{period.end:%H:%M}"
        parts.append(f"Period searched: {days[0]}" + (f" to {days[-1]}" if len(days) > 1 else "") + hours)
    if totals:
        parts.append(f"Totals for the period:\n{totals}")
    if entries:
        parts.append("Context from the user's activity history and notes:\n\n" + "\n\n".join(
            f"[{i}] {e.kind} | {e.when()} | {e.title}{f' ({e.detail})' if e.detail else ''}\n{e.text}"
            for i, e in enumerate(entries, start=1)
        ))
    elif not totals:
        parts.append("Context: No recorded activities or notes found for this query.")
    parts.append(f"User question: {question}")
    if not entries and not totals:
        parts.append(
            "If the conversation so far already answers it (e.g. a follow-up about your "
            "previous answer), answer from that; otherwise say honestly that there is no "
            "recorded context for this query."
            if has_history
            else "Answer honestly that there is no recorded context for this query."
        )
    return "\n\n".join(parts)


# Conversation history sent by the client is bounded server-side so a long chat can't
# blow up the prompt: at most 6 exchanges (12 messages), each truncated.
MAX_HISTORY_MESSAGES = 12
MAX_HISTORY_CHARS = 2000


def build_chat_system_prompt(
    active_instructions: list[str] | None, has_history: bool = False, cite: bool = False
) -> str:
    """The chat system prompt plus the user's enabled Instructions, in the same
    "User-defined rules" form the classification, journal and blog prompts use."""
    prompt = CHAT_SYSTEM_PROMPT + (CITATION_RULES if cite else "")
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
        content = turn.get("content") or ""
        if role == "assistant":
            content = strip_citations(content)
        content = content.strip()[:MAX_HISTORY_CHARS]
        if not content:
            continue
        if role == "user":
            pending_question = {"role": "user", "content": content}
        elif role == "assistant" and pending_question is not None:
            pairs += [pending_question, {"role": "assistant", "content": content}]
            pending_question = None
    # MAX_HISTORY_MESSAGES is even, so the slice still starts on a user turn.
    return pairs[-MAX_HISTORY_MESSAGES:]


def activity_filter(days: list[str] | None, categories: list[str] | None) -> dict:
    """ChromaDB ``where`` filter for the activity search. 2brn's own window is always
    left out, or chat answers by quoting its own screens (#381).

    ChromaDB takes exactly one operator at the top level, so several conditions must be
    combined with ``$and``: as plain keys the query is rejected, and chat would answer
    that nothing was recorded. It can't compare text by range, so days are listed.
    """
    conditions: list[dict] = [{"app_name": {"$ne": OWN_APP_NAME}}]
    if days:
        conditions.append({"date": {"$in": days}})
    if categories:
        conditions.append({"task_category": {"$in": categories}})
    return conditions[0] if len(conditions) == 1 else {"$and": conditions}


@dataclass(frozen=True)
class PreparedChat:
    """A question ready to stream: what the model is sent, and the numbered evidence in it."""

    messages: list[dict[str, str]]
    entries: list[Entry]


class ChatService:
    def __init__(self, chat_fn, stream_fn, embed_client, chroma_store):
        self._chat_fn = chat_fn
        self._stream_fn = stream_fn
        self._embed_client = embed_client
        self._store = chroma_store

    async def prepare(
        self,
        question: str,
        period: Period | None = None,
        categories: list[str] | None = None,
        instructions: list[str] | None = None,
        history: list[dict[str, str]] | None = None,
        cite: bool = False,
    ) -> PreparedChat:
        """Gather the evidence for `question` and build the model's messages.

        With a `period`, that is its totals and timeline plus the entries in it most
        similar to the question; without one, only the similar entries, from any date.
        Notes are always searched in full. `instructions` are the user's enabled rules;
        `history` is the prior conversation, placed before the grounded question so
        follow-ups keep their context. Retrieval embeds the previous question together
        with the current one, so a bare follow-up ("and Tuesday?") still finds memories.
        `cite` asks the model to cite entries by number, for clients that can show them.

        Raises RuntimeError when the question can't be processed (the route turns that
        into an SSE ``error`` event, so clients never mistake it for an answer).
        """
        turns = normalize_history(history)
        last_question = next((t["content"] for t in reversed(turns) if t["role"] == "user"), None)
        retrieval_text = f"{last_question}\n{question}" if last_question else question

        try:
            embedding = await self._embed_client.embed_query(retrieval_text)
        except Exception as exc:
            logger.exception("Failed to embed query")
            raise RuntimeError("Sorry, I couldn't process your question right now.") from exc

        totals, entries = "", []
        if period is not None:
            try:
                totals, entries = await describe_period(period, categories)
            except Exception:
                logger.exception("Could not summarise the period for chat")
        shown = {e.capture_id for e in entries if e.capture_id is not None}
        entries += [
            e for e in await self._similar_activities(embedding, period, categories)
            if e.capture_id not in shown
        ]
        entries += await self._similar_notes(embedding)

        messages = [
            {"role": "system", "content": build_chat_system_prompt(
                instructions, has_history=bool(turns), cite=cite,
            )},
            *turns,
            {"role": "user", "content": build_rag_prompt(
                question, entries, now=datetime.now(), period=period, totals=totals, has_history=bool(turns),
            )},
        ]
        return PreparedChat(messages=messages, entries=entries)

    def stream(self, prepared: PreparedChat) -> AsyncIterator[str]:
        """The model's answer to a prepared question, in chunks."""
        return self._stream_fn(prepared.messages)

    async def _similar_activities(
        self, embedding: list[float], period: Period | None, categories: list[str] | None
    ) -> list[Entry]:
        # The index filters by whole days, so part of a day is cut out of a larger result.
        whole_days = period is None or period.start.time() == period.end.time()
        try:
            found = await self._store.query(
                embedding=embedding,
                n_results=MAX_SEARCH_RESULTS if whole_days else MAX_SEARCH_RESULTS * 5,
                where=activity_filter(period.days() if period else None, categories),
            )
        except Exception:
            logger.exception("ChromaDB activity query failed")
            return []
        hits = []
        for doc_id, text, meta in _close_hits(found):
            start = utc_to_local(meta["timestamp"]) if meta.get("timestamp") else None
            if period and start and not period.start <= start < period.end:
                continue
            hits.append((doc_id, text, meta, start))
        hits = hits[:MAX_SEARCH_RESULTS]
        capture_ids = await capture_ids_for_activities(
            [int(doc_id.removeprefix("activity-")) for doc_id, *_ in hits if doc_id]
        )
        return [
            Entry(
                kind="activity",
                title=meta.get("app_name") or "unknown app",
                text=text,
                start=start,
                detail=", ".join(v for v in (meta.get("task_category"), meta.get("productivity_state")) if v),
                capture_id=capture_ids.get(int(doc_id.removeprefix("activity-"))) if doc_id else None,
            )
            for doc_id, text, meta, start in hits
        ]

    async def _similar_notes(self, embedding: list[float]) -> list[Entry]:
        try:
            found = await self._store.query_notes(embedding=embedding, n_results=5)
        except Exception:
            logger.exception("ChromaDB note query failed")
            return []
        return [
            Entry(
                kind="note",
                title=meta.get("title") or "untitled note",
                text=text,
                start=utc_to_local(meta["timestamp"]) if meta.get("timestamp") else None,
                detail=meta.get("notebook") or "",
            )
            for _, text, meta in _close_hits(found)
        ]


def _close_hits(found: dict) -> list[tuple[str, str, dict]]:
    """``(id, text, metadata)`` of each search result similar enough to be useful."""
    docs = (found.get("documents") or [[]])[0]
    ids = (found.get("ids") or [[""] * len(docs)])[0]
    metas = (found.get("metadatas") or [[]])[0]
    distances = (found.get("distances") or [[]])[0]
    return [
        (doc_id, doc, meta)
        for doc_id, doc, meta, dist in zip(ids, docs, metas, distances)
        if dist <= DISTANCE_CUTOFF
    ]
