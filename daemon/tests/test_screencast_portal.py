"""The ScreenCast portal client.

Pure parts (stream rects, request paths, the restore token file) run everywhere. The
D-Bus flow runs against a fake portal (tests/fake_screencast_portal.py) on a private
dbus-daemon, so only on Linux with dbus-daemon and jeepney installed.
"""

import os
import shutil
import stat
import subprocess
import sys
import threading
import time

import pytest

from brn_daemon.capture_wayland import portal
from brn_daemon.capture_wayland.portal import Stream

# --- pure ------------------------------------------------------------------------------------


def test_monitor_rects_follow_the_streams_in_order():
    streams = [Stream(41, (2560, 0), (1920, 1080)), Stream(42, (0, -200), (2560, 1440))]
    assert portal.monitor_rects(streams) == [
        {"left": 2560, "top": 0, "width": 1920, "height": 1080},
        {"left": 0, "top": -200, "width": 2560, "height": 1440},
    ]


def test_a_stream_without_a_position_makes_every_monitor_the_whole_desktop():
    # KDE's "full workspace" stream has a size but no position.
    streams = [Stream(41, (0, 0), (1920, 1080)), Stream(42, None, (4480, 1440))]
    assert portal.monitor_rects(streams) == [portal.WHOLE_DESKTOP, portal.WHOLE_DESKTOP]
    whole = portal.WHOLE_DESKTOP
    assert whole["left"] < -10000 and whole["left"] + whole["width"] > 10000


def test_parse_streams_reads_position_and_size_variants():
    results = {
        "streams": (
            "a(ua{sv})",
            [
                (41, {"position": ("(ii)", (10, 20)), "size": ("(ii)", (300, 200))}),
                (42, {"size": ("(ii)", (640, 480))}),
            ],
        )
    }
    assert portal._parse_streams(results) == [
        Stream(41, (10, 20), (300, 200)),
        Stream(42, None, (640, 480)),
    ]
    assert portal._parse_streams({}) == []


def test_request_path_is_built_from_the_unique_name_and_token():
    assert (
        portal.request_path(":1.42", "brn7") == "/org/freedesktop/portal/desktop/request/1_42/brn7"
    )


def test_restore_token_round_trip(tmp_path):
    path = tmp_path / "home" / portal.TOKEN_FILE
    assert portal.load_restore_token(path) is None
    portal.save_restore_token(path, "abc")
    assert portal.load_restore_token(path) == "abc"
    portal.save_restore_token(path, "def")  # single use: each new token replaces the last
    assert portal.load_restore_token(path) == "def"
    assert [p.name for p in path.parent.iterdir()] == [portal.TOKEN_FILE]  # no temp left
    if os.name != "nt":
        assert stat.S_IMODE(path.stat().st_mode) == 0o600
    portal.delete_restore_token(path)
    portal.delete_restore_token(path)  # deleting twice is fine
    assert portal.load_restore_token(path) is None


def test_an_empty_token_file_is_no_token(tmp_path):
    path = tmp_path / portal.TOKEN_FILE
    path.write_text("\n")
    assert portal.load_restore_token(path) is None


def test_no_session_bus_is_screencast_unavailable(monkeypatch, tmp_path):
    pytest.importorskip("jeepney")
    monkeypatch.delenv("DBUS_SESSION_BUS_ADDRESS", raising=False)
    with pytest.raises(portal.PortalError) as exc:
        portal.ScreenCastSession(tmp_path / portal.TOKEN_FILE).start()
    assert exc.value.reason == portal.SCREENCAST_UNAVAILABLE


# --- the D-Bus flow against a fake portal -----------------------------------------------------

BUS_CONFIG = """<!DOCTYPE busconfig PUBLIC "-//freedesktop//DTD D-Bus Bus Configuration 1.0//EN"
 "http://www.freedesktop.org/standards/dbus/1.0/busconfig.dtd">
<busconfig>
  <type>session</type>
  <listen>unix:dir={dir}</listen>
  <auth>EXTERNAL</auth>
  <policy context="default">
    <allow send_destination="*" eavesdrop="true"/>
    <allow eavesdrop="true"/>
    <allow own="*"/>
  </policy>
</busconfig>
"""


@pytest.fixture
def bus(tmp_path):
    """A private dbus-daemon with no service activation (so no real portal starts)."""
    daemon = shutil.which("dbus-daemon")
    if sys.platform != "linux" or not daemon:
        pytest.skip("needs Linux with dbus-daemon")
    pytest.importorskip("jeepney")
    config = tmp_path / "bus.conf"
    config.write_text(BUS_CONFIG.format(dir=tmp_path))
    proc = subprocess.Popen(
        [daemon, f"--config-file={config}", "--nofork", "--print-address=1"],
        stdout=subprocess.PIPE,
        text=True,
    )
    assert proc.stdout is not None
    address = proc.stdout.readline().strip()
    yield address
    proc.terminate()
    proc.wait(5)


@pytest.fixture
def fake(bus):
    from fake_screencast_portal import FakePortal

    fake = FakePortal(bus)
    yield fake
    fake.stop()


@pytest.fixture
def token_path(tmp_path):
    return tmp_path / "brn-home" / portal.TOKEN_FILE


@pytest.fixture
def sessions(bus, token_path):
    made = []

    def make():
        made.append(portal.ScreenCastSession(token_path, bus=bus))
        return made[-1]

    yield make
    for s in made:
        s.close()


@pytest.mark.timeout(30)
def test_first_start_asks_for_every_monitor_and_stores_the_token(fake, sessions, token_path):
    from fake_screencast_portal import fd_is_open

    session = sessions()
    streams = session.start()
    assert streams == [Stream(41, (0, 0), (2560, 1440)), Stream(42, (2560, 0), (1920, 1080))]
    assert fake.call_names() == [
        "Get",
        "CreateSession",
        "SelectSources",
        "Start",
        "OpenPipeWireRemote",
    ]
    options = fake.options("SelectSources")
    assert options["types"] == ("u", portal.SOURCE_MONITOR)
    assert options["multiple"] == ("b", True)
    assert options["persist_mode"] == ("u", portal.PERSIST_UNTIL_REVOKED)
    assert "restore_token" not in options
    assert "cursor_mode" not in options  # left to the portal
    assert portal.load_restore_token(token_path) == "token-2"
    assert session.fd is not None and fd_is_open(session.fd)
    fd = session.fd
    session.close()
    assert fake.session_closed.wait(5)  # Session.Close reached the portal
    assert not fd_is_open(fd)
    assert session.closed.is_set()


@pytest.mark.timeout(30)
def test_a_stored_token_is_passed_back_and_replaced(fake, sessions, token_path):
    portal.save_restore_token(token_path, "token-1")
    sessions().start()
    assert fake.options("SelectSources")["restore_token"] == ("s", "token-1")
    assert portal.load_restore_token(token_path) == "token-2"


@pytest.mark.timeout(30)
def test_no_token_from_start_deletes_the_stored_one(fake, sessions, token_path):
    portal.save_restore_token(token_path, "token-1")
    fake.start_token = None  # e.g. the user unticked "Remember"
    sessions().start()
    assert portal.load_restore_token(token_path) is None


@pytest.mark.timeout(30)
def test_cancelling_the_prompt_is_screencast_cancelled(fake, sessions, token_path):
    portal.save_restore_token(token_path, "token-1")
    fake.start_response = 1
    session = sessions()
    with pytest.raises(portal.PortalError) as exc:
        session.start()
    assert exc.value.reason == portal.SCREENCAST_CANCELLED
    assert session.fd is None
    assert "OpenPipeWireRemote" not in fake.call_names()


@pytest.mark.timeout(30)
def test_a_rejected_token_is_deleted(fake, sessions, token_path):
    portal.save_restore_token(token_path, "token-1")
    fake.select_response = 2
    with pytest.raises(portal.PortalError) as exc:
        sessions().start()
    assert exc.value.reason == portal.SCREENCAST_UNAVAILABLE
    assert portal.load_restore_token(token_path) is None


@pytest.mark.timeout(30)
def test_an_old_portal_without_restore_tokens_is_not_sent_them(fake, sessions, token_path):
    portal.save_restore_token(token_path, "token-1")
    fake.version, fake.start_token = 3, None
    sessions().start()
    options = fake.options("SelectSources")
    assert "persist_mode" not in options and "restore_token" not in options


@pytest.mark.timeout(30)
def test_no_streams_is_screencast_unavailable(fake, sessions):
    fake.streams = []
    with pytest.raises(portal.PortalError) as exc:
        sessions().start()
    assert exc.value.reason == portal.SCREENCAST_UNAVAILABLE


@pytest.mark.timeout(30)
def test_no_portal_on_the_bus_is_screencast_unavailable(sessions):
    with pytest.raises(portal.PortalError) as exc:
        sessions().start()
    assert exc.value.reason == portal.SCREENCAST_UNAVAILABLE


@pytest.mark.timeout(30)
def test_the_desktop_ending_the_session_sets_closed(fake, sessions):
    session = sessions()
    session.start()
    assert not session.closed.is_set()
    fake.end_session()
    assert session.closed.wait(5)
    assert session.closed_reason == "the desktop ended screen sharing"


@pytest.mark.timeout(30)
def test_closing_while_the_prompt_is_open_stops_start(fake, sessions):
    fake.answer_start = False
    session = sessions()
    errors = []

    def run():
        try:
            session.start()
        except portal.PortalError as e:
            errors.append(e)

    thread = threading.Thread(target=run)
    thread.start()
    deadline = time.monotonic() + 10
    while "Start" not in fake.call_names() and time.monotonic() < deadline:
        time.sleep(0.05)
    session.close()
    thread.join(5)
    assert not thread.is_alive()
    assert [e.reason for e in errors] == [portal.SCREENCAST_STOPPED]
