import logging
from collections.abc import AsyncIterator
from dataclasses import dataclass
from datetime import datetime

from brn_daemon.chat_citations import strip_citations
from brn_daemon.chat_context import Entry, describe_period
from brn_daemon.chat_dates import Period

logger = logging.getLogger(__name__)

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
        hours = (
            ""
            if period.end.time() == period.start.time()
            else f", {period.start:%H:%M}–{period.end:%H:%M}"
        )
        parts.append(
            f"Period searched: {days[0]}" + (f" to {days[-1]}" if len(days) > 1 else "") + hours
        )
    if totals:
        parts.append(f"Totals for the period:\n{totals}")
    if entries:
        parts.append(
            "Context from the user's activity history and notes:\n\n"
            + "\n\n".join(
                f"[{i}] {e.kind} | {e.when()} | {e.title}{f' ({e.detail})' if e.detail else ''}\n{e.text}"
                for i, e in enumerate(entries, start=1)
            )
        )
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
            'understand follow-up questions ("and Tuesday?", "shorter please").'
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


@dataclass(frozen=True)
class PreparedChat:
    """A question ready to stream: what the model is sent, and the numbered evidence in it."""

    messages: list[dict[str, str]]
    entries: list[Entry]


class ChatService:
    def __init__(self, chat_fn, stream_fn, search_index):
        self._chat_fn = chat_fn
        self._stream_fn = stream_fn
        self._search_index = search_index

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
            similar = await self._search_index.search(retrieval_text, period, categories)
        except Exception as exc:
            logger.exception("Search failed")
            raise RuntimeError("Sorry, I couldn't process your question right now.") from exc

        totals, entries = "", []
        if period is not None:
            try:
                totals, entries = await describe_period(period, categories)
            except Exception:
                logger.exception("Could not summarise the period for chat")
        shown = {e.capture_id for e in entries if e.capture_id is not None}
        entries += [e for e in similar if e.capture_id not in shown]

        messages = [
            {
                "role": "system",
                "content": build_chat_system_prompt(
                    instructions,
                    has_history=bool(turns),
                    cite=cite,
                ),
            },
            *turns,
            {
                "role": "user",
                "content": build_rag_prompt(
                    question,
                    entries,
                    now=datetime.now(),
                    period=period,
                    totals=totals,
                    has_history=bool(turns),
                ),
            },
        ]
        return PreparedChat(messages=messages, entries=entries)

    def stream(self, prepared: PreparedChat) -> AsyncIterator[str]:
        """The model's answer to a prepared question, in chunks."""
        return self._stream_fn(prepared.messages)
