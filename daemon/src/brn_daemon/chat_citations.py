"""Turns the model's citations into a reply's own source numbers (#383).

The model cites evidence by its number in the prompt ("[37]"). A reader wants 1, 2, 3 in
the order they appear, matching the list under the answer. ``CitationNumbers`` rewrites
them as the reply streams and remembers which entries were cited.
"""

from __future__ import annotations

import re

_CITATION = re.compile(r"\[(\d{1,3}(?:\s*,\s*\d{1,3})*)\]")
MAX_PER_STATEMENT = 3  # small models cite everything they were shown
_MAYBE_CITATION = re.compile(r"\[[\d,\s]{0,24}$")  # a chunk can end inside one


def strip_citations(text: str) -> str:
    """Remove citations from an earlier reply: its numbers belong to that reply's own
    sources, and the model would repeat them against this question's evidence."""
    return re.sub(r" ?" + _CITATION.pattern, "", text)


class CitationNumbers:
    def __init__(self, entry_count: int):
        self._entry_count = entry_count
        self._numbers: dict[int, int] = {}  # number in the prompt -> number in the reply
        self._held = ""
        self._in_a_row = 0  # citations since the last words

    @property
    def cited(self) -> list[int]:
        """The cited entries' prompt numbers (from 1), in the reply's order."""
        return list(self._numbers)

    def feed(self, chunk: str) -> str:
        """The text now safe to show; an unfinished citation is held for the next chunk."""
        text = self._held + chunk
        tail = _MAYBE_CITATION.search(text)
        cut = tail.start() if tail else len(text)
        self._held = text[cut:]
        shown, end = "", 0
        for match in _CITATION.finditer(text, 0, cut):
            shown += self._words(text[end : match.start()]) + self._renumber(match)
            end = match.end()
        return shown + self._words(text[end:cut])

    def _words(self, text: str) -> str:
        if text.strip(" ,;"):
            self._in_a_row = 0
        return text

    def finish(self) -> str:
        """Whatever is still held once the reply ends."""
        held, self._held = self._held, ""
        return held

    def _renumber(self, match: re.Match[str]) -> str:
        known = [n for n in map(int, match[1].split(",")) if 1 <= n <= self._entry_count]
        if not known:
            return match[0]  # not one of ours: leave the text alone
        known = known[: max(0, MAX_PER_STATEMENT - self._in_a_row)]
        self._in_a_row += len(known)
        return "".join(f"[{self._numbers.setdefault(n, len(self._numbers) + 1)}]" for n in known)
