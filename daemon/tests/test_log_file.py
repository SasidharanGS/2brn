"""The daemon's own log file, ~/.2brn/daemon.log (#359)."""

import logging
import plistlib
import shlex
import subprocess
import sys
from pathlib import Path
from unittest.mock import AsyncMock

import pytest
import uvicorn
from PIL import Image

from brn_daemon import main, shutdown
from brn_daemon.log_buffer import log_buffer
from brn_daemon.ocr import extract_text
from brn_daemon.user_data import mark_wipe_pending

PLIST = Path(__file__).parents[1] / "com.2brn.daemon.plist"


@pytest.fixture
def log_path(tmp_home):
    return tmp_home / "daemon.log"


@pytest.fixture(autouse=True)
def daemon_logging(tmp_home):
    """The daemon's logging, as set up when it starts (pytest swaps in its own)."""
    logging.getLogger().addHandler(main._stderr_handler)
    logging.getLogger().setLevel(logging.INFO)


async def _failing_init_db():
    raise RuntimeError("the database is broken")


def test_the_log_file_takes_over_from_stderr(log_path, monkeypatch, capsys):
    monkeypatch.setattr(main._stderr_handler, "stream", sys.stderr)
    log = logging.getLogger("brn_daemon.test")
    log_buffer._buf.clear()
    log.info("before")
    log_file = main._open_log_file()
    log.info("while open — ünïcode")
    main._close_log_file(log_file)
    log.info("after")

    text = log_path.read_text(encoding="utf-8")
    assert "while open — ünïcode" in text
    assert "before" not in text and "after" not in text
    stderr = capsys.readouterr().err
    assert "before" in stderr and "after" in stderr and "while open" not in stderr
    assert str(log_path) in stderr
    # The Debug panel's log has it all.
    messages = [line["msg"] for line in log_buffer.get()]
    assert [m for m in messages if not m.startswith("Logging to")] == [
        "before",
        "while open — ünïcode",
        "after",
    ]


def test_the_log_files_stay_under_20_mb(log_path):
    log_file = main._open_log_file()
    assert log_file.maxBytes * (log_file.backupCount + 1) == 20_000_000

    log_file.maxBytes = 1_000
    for i in range(200):
        logging.getLogger("brn_daemon.test").info("line %d %s", i, "x" * 50)
    names = sorted(p.name for p in log_path.parent.glob("daemon.log*"))
    assert names == ["daemon.log", "daemon.log.1", "daemon.log.2", "daemon.log.3"]
    assert all(p.stat().st_size <= 1_000 for p in log_path.parent.glob("daemon.log*"))


def test_uvicorn_errors_reach_the_file_but_requests_do_not(log_path):
    main.server_config("127.0.0.1")
    main._open_log_file()
    logging.getLogger("uvicorn.error").error("Exception in ASGI application")
    logging.getLogger("uvicorn.access").info("GET /status")
    text = log_path.read_text(encoding="utf-8")
    assert "Exception in ASGI application" in text
    assert "GET /status" not in text


def test_rapidocr_logs_to_the_file_instead_of_stderr(log_path):
    main._open_log_file()
    log = logging.getLogger("RapidOCR")
    assert log.handlers == []
    log.error("from the library")
    assert log_path.read_text(encoding="utf-8").count("from the library") == 1


def test_a_screen_without_text_is_not_a_warning(log_path):
    main._open_log_file()
    assert extract_text(Image.new("RGB", (100, 100))) == ""
    assert "RapidOCR" not in log_path.read_text(encoding="utf-8")


def test_a_failed_start_is_in_the_file_and_has_an_exit_code(log_path, monkeypatch):
    monkeypatch.setattr(main, "init_db", _failing_init_db)
    monkeypatch.setattr(shutdown, "_server", None)
    with pytest.raises(SystemExit) as stopped:
        shutdown.serve(uvicorn.Config(main.create_app(), port=0, log_config=None))
    assert stopped.value.code == 1
    assert "the database is broken" in log_path.read_text(encoding="utf-8")


async def test_the_file_opens_only_after_an_interrupted_wipe_is_finished(log_path, monkeypatch):
    log_path.write_text("from before the wipe", encoding="utf-8")
    mark_wipe_pending()
    monkeypatch.setattr(main, "init_db", _failing_init_db)
    with pytest.raises(RuntimeError):
        async with main.lifespan(main.create_app()):
            pass
    assert "from before the wipe" not in log_path.read_text(encoding="utf-8")
    assert not log_path.with_name("wipe-pending").exists()


async def test_delete_all_my_data_closes_the_file_before_the_wipe(log_path, monkeypatch):
    """Windows can't delete an open file, so an open log would leave the wipe unfinished."""
    open_during_wipe = []
    monkeypatch.setattr(
        main,
        "wipe_brn_home",
        lambda: open_during_wipe.extend(
            h for h in logging.getLogger().handlers if isinstance(h, main.RotatingFileHandler)
        ),
    )
    monkeypatch.setattr(main, "start_wayland_capture", lambda: None)

    monkeypatch.setattr(main, "_capture_loop", AsyncMock())
    # After 21:00 the daemon writes today's journal when it starts.
    monkeypatch.setattr(main.ChatClient, "complete", AsyncMock(return_value="An entry"))
    app = main.create_app()
    async with main.lifespan(app):
        assert log_path.exists()
        app.state.context.wipe_on_shutdown = True
    assert open_during_wipe == []


@pytest.mark.skipif(sys.platform == "win32", reason="the LaunchAgent runs /bin/sh")
def test_the_launch_agent_keeps_only_the_last_starts_errors(tmp_path):
    job = plistlib.loads(PLIST.read_bytes())
    assert "StandardOutPath" not in job and "StandardErrorPath" not in job
    (tmp_path / "Library" / "Logs").mkdir(parents=True)
    fake_python = tmp_path / "python3"
    fake_python.write_text('#!/bin/sh\necho "$$ $*" >&2\n', encoding="utf-8")
    fake_python.chmod(0o755)
    shell, flag, script = job["ProgramArguments"]
    script = script.replace(
        '"/path/to/2brn/daemon/.venv/bin/python3"', shlex.quote(str(fake_python))
    )
    for _ in range(2):
        proc = subprocess.Popen([shell, flag, script], env={"HOME": str(tmp_path)})
        assert proc.wait(timeout=10) == 0
    # One line, from the second start, by the process launchd itself started (so it's the
    # daemon that launchd signals, not the shell).
    errors = (tmp_path / "Library" / "Logs" / "2brn-daemon-start.log").read_text(encoding="utf-8")
    assert errors == f"{proc.pid} -m brn_daemon.main\n"
