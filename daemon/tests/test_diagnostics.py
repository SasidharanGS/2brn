""" "Copy diagnostics" must never leak what 2brn captures or knows about the user."""

import ast
import logging
import sys
from pathlib import Path

import pytest
from httpx import ASGITransport, AsyncClient

from brn_daemon.diagnostics import (
    REDACTED,
    WITHHELD,
    build_report,
    provider_location,
    safe_message,
    scrub,
)
from brn_daemon.log_buffer import LogBuffer, LogBufferHandler, log_buffer
from brn_daemon.main import app, create_app
from brn_daemon.search_index import SearchIndex

# Things that must never appear in diagnostics.
API_KEY = "sk-proj-AbCdEf0123456789xyzXYZ"
API_TOKEN = "Zq3vN8sW1pLk7cR2tY5uB0mXa9eHj4dGf6iOyKwTsQx"  # secrets.token_urlsafe(32)-shaped
BEARER = "Bearer eyJhbGciOiJIUzI1NiJ9.payload.sig"
EMAIL = "jane.doe@example.com"
HOME_PATH = str(Path.home() / "Documents" / "Quarterly plan.pdf")
OTHER_HOME_PATH = "/Users/jane/Desktop/salary-review.xlsx"
OCR_TEXT = "Confidential: layoffs planned for Q3 — do not share"
WINDOW_TITLE = "Inbox (3) — Re: divorce lawyer appointment"
PASSWORD = "hunter2-secret"

SECRETS = [
    API_KEY,
    API_TOKEN,
    BEARER,
    "eyJhbGciOiJIUzI1NiJ9",
    EMAIL,
    HOME_PATH,
    "Quarterly plan",
    OTHER_HOME_PATH,
    "salary-review",
    "jane",
    OCR_TEXT,
    "layoffs",
    WINDOW_TITLE,
    "divorce",
    PASSWORD,
]


def _record(name, msg, args=(), level=logging.INFO, exc_info=None):
    return logging.LogRecord(
        name=name, level=level, pathname="", lineno=0, msg=msg, args=args, exc_info=exc_info
    )


def _assert_clean(text: str) -> None:
    for secret in SECRETS:
        assert secret not in text, f"{secret!r} leaked into diagnostics:\n{text}"


# ── safe_message: own loggers keep the static template + numeric args only ──


def test_numeric_args_are_kept():
    rec = _record("brn_daemon.inference", "Capture #%d → inference done → activity #%d", (12, 34))
    assert safe_message(rec) == "Capture #12 → inference done → activity #34"


def test_text_args_are_redacted():
    rec = _record(
        "brn_daemon.inference", "Failed to parse inference response | raw: %s", (OCR_TEXT,)
    )
    assert safe_message(rec) == f"Failed to parse inference response | raw: {REDACTED}"


@pytest.mark.parametrize(
    "arg", [API_KEY, API_TOKEN, BEARER, EMAIL, HOME_PATH, OCR_TEXT, WINDOW_TITLE, PASSWORD]
)
def test_every_kind_of_sensitive_arg_is_redacted(arg):
    rec = _record("brn_daemon.capture", "Could not get active app: %s (%r)", (arg, arg))
    out = safe_message(rec)
    assert out == f"Could not get active app: {REDACTED} ({REDACTED})"
    _assert_clean(out)


def test_mixed_args_with_width_and_precision():
    rec = _record(
        "brn_daemon.joplin_watcher",
        "Embedded %3d chunks (%.1f%%) from note '%s'",
        (5, 12.345, WINDOW_TITLE),
    )
    assert safe_message(rec) == f"Embedded   5 chunks (12.3%) from note '{REDACTED}'"


def test_mapping_args():
    rec = _record("brn_daemon.x", "%(n)d notes for %(title)s", ({"n": 3, "title": WINDOW_TITLE},))
    assert safe_message(rec) == f"3 notes for {REDACTED}"


def test_template_with_missing_args_does_not_raise():
    rec = _record("brn_daemon.x", "%s and %d", (1,))
    assert safe_message(rec) == f"1 and {REDACTED}"


def test_non_string_message_is_redacted():
    rec = _record("brn_daemon.x", ValueError(OCR_TEXT))
    assert safe_message(rec) == REDACTED


def test_exception_adds_class_name_only():
    try:
        raise RuntimeError(f"provider echoed: {OCR_TEXT} key={API_KEY}")
    except RuntimeError:
        rec = _record(
            "brn_daemon.inference",
            "Inference failed for capture %d",
            (7,),
            level=logging.ERROR,
            exc_info=sys.exc_info(),
        )
    out = safe_message(rec)
    assert out == "Inference failed for capture 7 [RuntimeError]"
    _assert_clean(out)


def test_third_party_messages_are_withheld():
    rec = _record(
        "openai",
        f"Request to provider failed: messages=[{OCR_TEXT}] Authorization: {BEARER}",
        level=logging.ERROR,
    )
    assert safe_message(rec) == WITHHELD
    # A logger merely *starting* with our name isn't ours.
    assert safe_message(_record("brn_daemon_fork", "x %s", (OCR_TEXT,))) == WITHHELD


# ── scrub: second line of defence over everything ──


@pytest.mark.parametrize(
    "text",
    [
        f"key {API_KEY} here",
        f"token {API_TOKEN}",
        f"Authorization: {BEARER}",
        f"contact {EMAIL}",
        f"open {HOME_PATH} now",
        f"open {OTHER_HOME_PATH}",
        f"password={PASSWORD}",
        f"api_key: '{PASSWORD}'",
        f"https://jane:{PASSWORD}@gateway.internal/v1",
    ],
)
def test_scrub_removes_secrets(text):
    _assert_clean(scrub(text))


def test_scrub_leaves_ordinary_text_alone():
    text = "Capture #12 → inference queued; Local API authentication: enabled"
    assert scrub(text) == text


def test_provider_location():
    assert provider_location("") == "not set"
    assert provider_location("http://127.0.0.1:11434/v1") == "local"
    assert provider_location("http://localhost:8080") == "local"
    assert provider_location(f"https://jane:{PASSWORD}@gateway.internal/v1") == "remote"


# ── build_report ──

STATUS = {
    "paused": False,
    "capture_count_today": 42,
    "last_captured_at": "2026-11-29T09:58:12",
    "dropped_inferences": 1,
    "inference_queue_depth": 2,
    "failed_captures": 3,
    "activity_memories": 1200,
    "note_memories": 30,
    "daemon_version": "0.1.0",
    "python_version": "3.12.4",
    "capture_interval_seconds": 60,
    "chat_provider_type": "openai_compatible",
    "chat_model": "gpt-4o-mini",
    "chat_provider_location": "remote",
    "lan_access": False,
    "joplin_enabled": True,
}


def _fixture_lines():
    buf = LogBuffer()
    for rec in [
        _record("brn_daemon.capture_pipeline", "Capture #%d → inference queued", (12,)),
        _record(
            "brn_daemon.capture",
            "Could not get active app: %s",
            (WINDOW_TITLE,),
            level=logging.DEBUG,
        ),
        _record(
            "brn_daemon.inference",
            "Failed to parse inference response | raw: %s",
            (OCR_TEXT,),
            level=logging.WARNING,
        ),
        _record("brn_daemon.purge", "Could not delete file %s", (HOME_PATH,), level=logging.ERROR),
        _record(
            "brn_daemon.routes.plugins_routes",
            "Could not save env %s for plugin %s",
            (API_KEY, PASSWORD),
        ),
        _record("openai", f"AuthenticationError: {BEARER} for {EMAIL}", level=logging.ERROR),
    ]:
        buf.append(rec)
    return buf.get()


def test_report_contains_status_and_logs_but_nothing_sensitive():
    lines = _fixture_lines()
    # The raw buffer still holds the full messages (shown in the app's own log view)…
    assert any(OCR_TEXT in line["msg"] for line in lines)
    report = build_report(STATUS, lines)
    # …but the report never uses them.
    _assert_clean(report)
    assert "version: 0.1.0 (Python 3.12.4)" in report
    assert "captures today: 42" in report
    assert "inference queue: 2 queued, 1 dropped, 3 failed" in report
    assert "chat provider: openai_compatible / gpt-4o-mini (remote)" in report
    assert "Joplin sync: on" in report
    assert "brn_daemon.capture_pipeline: Capture #12 → inference queued" in report
    assert f"brn_daemon.inference: Failed to parse inference response | raw: {REDACTED}" in report
    assert f"openai: {WITHHELD}" in report


def test_report_with_no_logs():
    assert "(none)" in build_report(STATUS, [])


# ── the route, end to end through the real logging pipeline ──


@pytest.fixture
def buffered_logging():
    log_buffer._buf.clear()
    handler = LogBufferHandler(log_buffer)
    root = logging.getLogger()
    old_level = root.level
    root.setLevel(logging.DEBUG)
    root.addHandler(handler)
    yield
    root.removeHandler(handler)
    root.setLevel(old_level)
    log_buffer._buf.clear()


@pytest.mark.asyncio
async def test_diagnostics_route_is_redacted(buffered_logging):
    log = logging.getLogger("brn_daemon.inference")
    log.info("Capture #%d → inference queued", 99)
    log.warning("Failed to parse inference response | raw: %s", OCR_TEXT)
    log.debug("Could not get active app: %s", WINDOW_TITLE)
    log.error("Could not delete file %s (token %s, %s)", HOME_PATH, API_TOKEN, EMAIL)
    try:
        raise ValueError(f"{API_KEY} {BEARER}")
    except ValueError:
        log.exception("Inference failed for capture %d", 5)
    logging.getLogger("openai").error("401 for key %s: %s", API_KEY, OCR_TEXT)

    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        resp = await client.get("/debug/diagnostics")
    assert resp.status_code == 200
    assert resp.headers["content-type"].startswith("text/plain")
    text = resp.text
    _assert_clean(text)
    assert "Capture #99 → inference queued" in text
    assert "Inference failed for capture 5 [ValueError]" in text
    assert f"openai: {WITHHELD}" in text


async def test_diagnostics_work_when_the_database_is_damaged(tmp_home, search_model):
    (tmp_home / "2brn.db").write_bytes(b"not a database" * 100)
    app = create_app()
    app.state.context.search_index = SearchIndex(search_model)
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        resp = await client.get("/debug/diagnostics")
    assert "memories: 0 activities, 0 notes" in resp.text


# ── the invariant the allow-list relies on ──

_LOG_METHODS = {"debug", "info", "warning", "warn", "error", "exception", "critical", "log"}


def test_every_daemon_log_call_uses_a_literal_format_string():
    """Log templates are copied into diagnostics verbatim, so they must be static
    text from the source code — never f-strings, ``.format()`` or concatenation
    that would bake runtime data (titles, OCR text, paths) into the template."""
    src = Path(__file__).resolve().parents[1] / "src" / "brn_daemon"
    offenders = []
    for path in src.rglob("*.py"):
        for node in ast.walk(ast.parse(path.read_text(), filename=str(path))):
            if not (
                isinstance(node, ast.Call)
                and isinstance(node.func, ast.Attribute)
                and node.func.attr in _LOG_METHODS
                and isinstance(node.func.value, ast.Name)
                and node.func.value.id in {"logger", "log", "_log", "logging", "_logger"}
            ):
                continue
            args = node.args[1:] if node.func.attr == "log" else node.args
            if not args or not (
                isinstance(args[0], ast.Constant) and isinstance(args[0].value, str)
            ):
                offenders.append(f"{path.relative_to(src)}:{node.lineno}")
    assert not offenders, f"log calls without a literal format string: {offenders}"
