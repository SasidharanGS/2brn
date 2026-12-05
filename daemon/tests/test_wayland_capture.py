"""Wayland capture for the capture loop (capture_wayland.screencast), with a fake portal
session and a fake PipeWire reader: what grab() returns or why it holds back."""

import threading
import time

import pytest

from brn_daemon.capture import CaptureUnavailable
from brn_daemon.capture_wayland import portal, screencast
from brn_daemon.capture_wayland.portal import Stream

STREAMS = [Stream(41, (0, 0), (2560, 1440)), Stream(42, (2560, 0), (1920, 1080))]


class FakeSession:
    made = []

    def __init__(self, token_path=None):
        self.release = threading.Event()
        self.fail = None
        self.closed = threading.Event()
        self.closed_reason = ""
        self.fd = 99
        self.close_calls = 0
        FakeSession.made.append(self)

    def start(self):
        self.release.wait(10)
        if self.fail:
            raise portal.PortalError(self.fail, "fake")
        if self.closed.is_set():
            raise portal.PortalError(portal.SCREENCAST_STOPPED, "closed while waiting")
        return STREAMS

    def close(self):
        self.close_calls += 1
        self.closed_reason = self.closed_reason or "closed by 2brn"
        self.closed.set()


class FakeCapture:
    made = []
    fail = False

    def __init__(self, nodes, fd=None):
        if FakeCapture.fail:
            raise OSError("no python")
        self.nodes, self.fd = nodes, fd
        self.frames = {41: (4, 2, bytes(range(24)))}  # nothing from node 42 yet
        self.stopped = False
        self.state = "streaming"
        self.closed = False
        FakeCapture.made.append(self)

    def get_frame(self, node):
        return None if self.stopped else self.frames.get(node)

    def close(self):
        self.closed = True


@pytest.fixture
def wayland(monkeypatch):
    FakeSession.made, FakeCapture.made, FakeCapture.fail = [], [], False
    monkeypatch.setattr(screencast.portal, "ScreenCastSession", FakeSession)
    monkeypatch.setattr(screencast, "PipeWireCapture", FakeCapture)
    capture = screencast.WaylandCapture()
    yield capture
    for s in FakeSession.made:
        s.release.set()
    capture.close()


def _reason(capture):
    with pytest.raises(CaptureUnavailable) as exc:
        capture.grab()
    return exc.value.reason


def _wait(predicate, timeout=5.0):
    deadline = time.monotonic() + timeout
    while not predicate():
        assert time.monotonic() < deadline, "timed out"
        time.sleep(0.01)


def _running(capture):
    try:
        capture.grab()
        return True
    except CaptureUnavailable:
        return False


def test_nothing_is_captured_before_start(wayland):
    assert _reason(wayland) == portal.SCREENCAST_STOPPED


def test_pending_while_the_prompt_is_open_then_frames(wayland):
    wayland.start()
    wayland.start()  # already starting: no second prompt
    assert len(FakeSession.made) == 1
    assert _reason(wayland) == screencast.SCREENCAST_PENDING
    FakeSession.made[0].release.set()
    _wait(lambda: _running(wayland))
    grabs = wayland.grab()
    assert [(i, img.size, rect) for i, img, rect in grabs] == [
        (1, (4, 2), {"left": 0, "top": 0, "width": 2560, "height": 1440}),
    ]  # monitor 2 has no frame yet: skipped this tick
    assert grabs[0][1].tobytes() == bytes(range(24))
    assert FakeCapture.made[0].nodes == [41, 42] and FakeCapture.made[0].fd == 99
    wayland.start()  # running: nothing to do
    assert len(FakeSession.made) == 1


@pytest.mark.parametrize("reason", [portal.SCREENCAST_CANCELLED, portal.SCREENCAST_UNAVAILABLE])
def test_a_failed_start_stays_failed_until_started_again(wayland, reason):
    wayland.start()
    FakeSession.made[0].fail = reason
    FakeSession.made[0].release.set()
    _wait(lambda: _reason(wayland) != screencast.SCREENCAST_PENDING)
    assert _reason(wayland) == reason
    assert _reason(wayland) == reason  # never re-prompts on its own
    assert len(FakeSession.made) == 1
    wayland.start()  # Resume
    assert len(FakeSession.made) == 2
    FakeSession.made[1].release.set()
    _wait(lambda: _running(wayland))


def _start_running(wayland):
    wayland.start()
    FakeSession.made[-1].release.set()
    _wait(lambda: _running(wayland))
    return FakeSession.made[-1], FakeCapture.made[-1]


def test_the_desktop_ending_sharing_stops_capture(wayland):
    session, cap = _start_running(wayland)
    session.closed_reason = "the desktop ended screen sharing"
    session.closed.set()
    assert _reason(wayland) == portal.SCREENCAST_STOPPED
    assert cap.closed and session.close_calls == 1
    assert _reason(wayland) == portal.SCREENCAST_STOPPED  # no auto-restart
    assert len(FakeSession.made) == 1
    wayland.start()
    assert len(FakeSession.made) == 2


def test_the_reader_ending_stops_capture(wayland):
    session, cap = _start_running(wayland)
    cap.stopped, cap.state = True, "crashed: helper exit code -11"
    assert _reason(wayland) == portal.SCREENCAST_STOPPED
    assert cap.closed and session.closed.is_set()


def test_a_reader_that_cannot_start_is_stopped(wayland):
    FakeCapture.fail = True
    wayland.start()
    FakeSession.made[0].release.set()
    _wait(lambda: _reason(wayland) != screencast.SCREENCAST_PENDING)
    assert _reason(wayland) == portal.SCREENCAST_STOPPED
    assert FakeSession.made[0].closed.is_set()


def test_close_while_the_prompt_is_open(wayland):
    wayland.start()
    wayland.close()
    FakeSession.made[0].release.set()
    time.sleep(0.2)
    assert _reason(wayland) == portal.SCREENCAST_STOPPED
    assert FakeCapture.made == []
