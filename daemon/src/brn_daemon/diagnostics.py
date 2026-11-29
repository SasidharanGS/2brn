"""Redacted diagnostics for bug reports ("Copy diagnostics" in the app).

2brn never sends anything automatically: the user copies this text and decides
whether to paste it into a bug report. So it must never contain what the app
captures or knows about the user.

Redaction rule — allow-list what goes in, then scrub as a second line of defence:

1. **Status**: only the fixed fields picked in :func:`build_report` — versions,
   counts, booleans and component states. No titles, OCR text, notes, journal,
   chat, keys, tokens or URLs (the provider URL is reduced to ``local`` /
   ``remote`` / ``not set``).
2. **Log lines**: timestamp, level, logger name and a *safe message*
   (:func:`safe_message`):

   - For 2brn's own loggers (``brn_daemon.*``) the safe message is the static
     format string written in the source code, e.g. ``"Inference failed for
     capture %d"``. Arguments are dropped — only ``int``/``float`` arguments
     (counts, ids) are filled in; every other argument becomes ``<redacted>``,
     because that is where window titles, OCR text, file paths and errors that
     echo content end up. ``tests/test_diagnostics.py`` enforces that every
     logging call in ``brn_daemon`` uses a literal format string, so the
     template itself never carries runtime data.
   - For any other logger (third-party libraries) the message is withheld
     entirely: we can't know what they interpolate into their messages.
   - If an exception is attached, only its class name is added (never its
     message, which can quote content).
3. **Scrub** (:func:`scrub`) runs over everything above anyway: bearer tokens,
   ``key=value`` secrets, ``sk-…`` keys, long token-like strings, URL
   credentials, email addresses and paths under the user's home directory.
"""
from __future__ import annotations

import logging
import re
from collections.abc import Mapping
from pathlib import Path
from urllib.parse import urlparse

REDACTED = "<redacted>"
WITHHELD = "<message withheld: third-party logger>"
OWN_LOGGER = "brn_daemon"

# A %-style conversion spec: %(name)s, %5.2f, %-10s, %%, …
_SPEC = re.compile(r"%(?:\((?P<key>[^)]*)\))?[#0\- +]*(?:\d+|\*)?(?:\.(?:\d+|\*))?[hlL]?(?P<conv>[diouxXeEfFgGcrsa%])")


def _is_number(value: object) -> bool:
    return isinstance(value, int | float)


def _fill_template(template: str, args: object) -> str:
    """Fill a %-style template, keeping only numeric arguments."""
    positional = list(args) if isinstance(args, tuple) else []
    mapping = args if isinstance(args, Mapping) else {}

    def replace(match: re.Match[str]) -> str:
        if match.group("conv") == "%":
            return "%"
        key = match.group("key")
        if key is not None:
            value = mapping.get(key)
        elif positional:
            value = positional.pop(0)
        else:
            return REDACTED
        if not _is_number(value):
            return REDACTED
        try:
            spec = match.group(0).replace(f"({key})", "") if key is not None else match.group(0)
            return spec % value
        except (TypeError, ValueError):
            return REDACTED

    return _SPEC.sub(replace, template)


def safe_message(record: logging.LogRecord) -> str:
    """The part of a log record that may appear in diagnostics (see module docstring)."""
    if record.name == OWN_LOGGER or record.name.startswith(OWN_LOGGER + "."):
        if isinstance(record.msg, str):
            msg = _fill_template(record.msg, record.args) if record.args else record.msg
        else:
            msg = REDACTED
    else:
        msg = WITHHELD
    if record.exc_info and record.exc_info[0] is not None:
        msg += f" [{record.exc_info[0].__name__}]"
    return scrub(msg)


_HOME_PATH = re.compile(r"(?:/Users/|/home/|[A-Za-z]:\\Users\\)[^\s\"'<>]+")
_SCRUBBERS: list[tuple[re.Pattern[str], str]] = [
    (re.compile(r"(?i)\bbearer\s+[^\s\"']+"), "Bearer " + REDACTED),
    (re.compile(r"(?i)\b(api[_-]?key|token|secret|password|passwd|pwd|authorization)\b([\"']?\s*[:=]\s*[\"']?)[^\s\"',;&]+"),
     r"\1\2" + REDACTED),
    (re.compile(r"(?i)\b(?:sk|pk|rk)-[A-Za-z0-9_\-]{8,}"), REDACTED),
    (re.compile(r"://[^/\s:@]+:[^/\s@]+@"), "://" + REDACTED + "@"),
    (re.compile(r"[\w.+\-]+@[\w\-]+(?:\.[\w\-]+)+"), "<email>"),
    # Anything that looks like a generated token/key (the API token is 43 chars).
    (re.compile(r"\b[A-Za-z0-9_\-]{32,}\b"), REDACTED),
]


def scrub(text: str) -> str:
    """Remove secrets, email addresses and home-directory paths from ``text``."""
    home = str(Path.home())
    if len(home) > 1:
        text = re.sub(re.escape(home) + r"[^\s\"'<>]*", "~/<path>", text)
    text = _HOME_PATH.sub("~/<path>", text)
    for pattern, replacement in _SCRUBBERS:
        text = pattern.sub(replacement, text)
    return text


def provider_location(base_url: str) -> str:
    """Reduce a provider URL to ``local`` / ``remote`` / ``not set``."""
    if not base_url:
        return "not set"
    host = urlparse(base_url).hostname or ""
    return "local" if host in ("localhost", "127.0.0.1", "::1") else "remote"


def _on_off(value: bool) -> str:
    return "on" if value else "off"


def build_report(status: Mapping, lines: list[dict]) -> str:
    """Render the daemon half of the diagnostics as plain text.

    ``status`` is built by the ``/debug/diagnostics`` route; ``lines`` are log
    buffer entries (``ts``, ``level``, ``logger``, ``safe_msg``). Only the fields
    named here are read, and raw log messages (``msg``) are never used.
    """
    s = status
    out = [
        "Daemon",
        f"  version: {s['daemon_version']} (Python {s['python_version']})",
        f"  status: {'paused' if s['paused'] else 'capturing'}",
        f"  captures today: {int(s['capture_count_today'])}",
        f"  last capture: {s['last_captured_at'] or 'none'}",
        f"  capture interval: {int(s['capture_interval_seconds'])}s",
        f"  inference queue: {int(s['inference_queue_depth'])} queued,"
        f" {int(s['dropped_inferences'])} dropped, {int(s['failed_captures'])} failed",
        f"  memories: {int(s['activity_memories'])} activities, {int(s['note_memories'])} notes",
        f"  chat provider: {s['chat_provider_type']} / {s['chat_model'] or 'no model'}"
        f" ({s['chat_provider_location']})",
        f"  embed provider: {s['embed_provider_type']} / {s['embed_model'] or 'no model'}"
        f" ({s['embed_provider_location']})",
        f"  phone access over Wi-Fi: {_on_off(s['lan_access'])}",
        f"  Joplin sync: {_on_off(s['joplin_enabled'])}",
        "",
        f"Recent daemon logs (last {len(lines)}; message details removed)",
    ]
    if not lines:
        out.append("  (none)")
    for line in lines:
        out.append(f"  {line['ts']} {line['level']:<7} {line.get('logger', '?')}: {line.get('safe_msg', REDACTED)}")
    return scrub("\n".join(out)) + "\n"
