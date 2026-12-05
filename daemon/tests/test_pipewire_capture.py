"""Wayland capture's PipeWire reader: the daemon side, the helper loop, and real PipeWire.

The unit tests run everywhere: the daemon side against a fake helper
(tests/fake_pipewire_helper.py), the helper's forwarding loop against a fake session.
The integration tests need a running PipeWire + WirePlumber and GStreamer's
pipewiresink as the producer; they run only when BRN_PIPEWIRE_TEST=1 (the PipeWire
workflow sets that up on Linux).
"""

import io
import json
import os
import signal
import subprocess
import sys
import threading
import time

import pytest

from brn_daemon.capture_wayland import pipewire_capture as pc
from brn_daemon.capture_wayland import pipewire_helper as helper
from brn_daemon.capture_wayland import pipewire_pod as pod

# --- unit: daemon side against a fake helper ---------------------------------------------


@pytest.fixture
def fake_helper(monkeypatch):
    monkeypatch.setattr(pc, "HELPER_MODULE", "tests.fake_pipewire_helper")
    made = []

    def start(mode, nodes=(5, 7)):
        monkeypatch.setenv("FAKE_PW_MODE", mode)
        cap = pc.PipeWireCapture(nodes)
        made.append(cap)
        return cap

    yield start
    for cap in made:
        cap.close()


def test_keeps_the_latest_frame_per_node(fake_helper):
    cap = fake_helper("frames")
    assert cap.wait_for(lambda: cap.frames == 2, 20), cap.state
    assert cap.get_frame(5) == (2, 1, bytes([5]) * 6)
    assert cap.get_frame(7) == (3, 1, bytes([7]) * 9)
    assert cap.get_frame(9) is None  # a node with nothing yet: skip it this tick
    assert not cap.stopped
    cap.close()
    assert cap.stopped
    assert cap.get_frame(5) is None  # never a stale frame once stopped
    if sys.platform != "win32":  # Windows has no SIGTERM handler to run
        assert cap.state == "ended: stopped"


def test_a_crashed_helper_stops_capture_and_keeps_no_frame(fake_helper):
    cap = fake_helper("crash")
    assert cap.wait_for(lambda: cap.stopped, 20), cap.state
    assert cap.state.startswith("crashed: helper exit code"), cap.state
    assert cap.frames == 2
    assert cap.get_frame(5) is None


def test_the_helper_says_why_it_ended(fake_helper):
    cap = fake_helper("ended")
    assert cap.wait_for(lambda: cap.stopped, 20), cap.state
    assert cap.state == "ended: source removed (node 7)"


def test_a_torn_message_is_not_a_frame(fake_helper):
    cap = fake_helper("torn")
    assert cap.wait_for(lambda: cap.stopped, 20), cap.state
    assert cap.state == "ended: helper exited"
    assert cap.frames == 0


def test_the_real_helper_says_why_when_pipewire_is_missing():
    if os.environ.get("BRN_PIPEWIRE_TEST"):
        pytest.skip("PipeWire is available here")
    cap = pc.PipeWireCapture([1])
    try:
        # Without libpipewire (macOS/Windows), or without a PipeWire daemon, it says why.
        assert cap.wait_for(lambda: cap.stopped, 20), cap.state
        assert cap.state.startswith("ended"), cap.state
        assert cap.frames == 0
    finally:
        cap.close()


# --- unit: the helper's forwarding loop against a fake session -----------------------------


class FakeStream:
    def __init__(self):
        self.state = "connecting"
        self.seq = 0
        self.latest = None


class FakeSession:
    def __init__(self, nodes):
        self.cond = threading.Condition()
        self.version = 0
        self.ended = None
        self.streams = {n: FakeStream() for n in nodes}

    def push(self, node, value):
        with self.cond:
            s = self.streams[node]
            s.state = "streaming"
            s.latest = pod.RawFrame(bytes([value, value, value, 0]), pod.VIDEO_RGBX, 1, 1, 4)
            s.seq += 1
            self.version += 1
            self.cond.notify_all()

    def end(self, reason):
        with self.cond:
            self.ended = reason
            self.version += 1
            self.cond.notify_all()


def _messages(data):
    out, off = [], 0
    while off < len(data):
        kind, node, w, h, n = pc.HEADER.unpack_from(data, off)
        off += pc.HEADER.size
        out.append((kind, node, data[off:off + n]))
        off += n
    return out


def test_helper_loop_throttles_each_node_and_sends_the_last_frame():
    session, out, stopping = FakeSession([1, 2]), io.BytesIO(), threading.Event()
    loop = threading.Thread(target=helper.run, args=(session, out, 0.3, stopping))
    started = time.monotonic()
    loop.start()
    for value in range(1, 21):  # 20 frames in 1 s on node 1
        session.push(1, value)
        time.sleep(0.05)
    session.push(2, 99)
    time.sleep(0.6)  # past one interval: the trailing frame is due
    session.end("source removed (node 1)")
    loop.join(5)
    elapsed = time.monotonic() - started  # slow CI runners stretch the sleeps
    msgs = _messages(out.getvalue())
    node1 = [p for k, n, p in msgs if k == pc.FRAME and n == 1]
    assert 2 <= len(node1) <= elapsed / 0.3 + 1  # about one per 0.3 s, not one per push
    assert node1[-1] == bytes([20]) * 3  # the newest one always arrives
    assert [p for k, n, p in msgs if k == pc.FRAME and n == 2] == [bytes([99]) * 3]
    assert (pc.STATE, 1, b"streaming") in msgs
    assert msgs[-1] == (pc.STATE, 0, b"ended: source removed (node 1)")


def test_helper_loop_says_stopped_when_asked_to_stop():
    session, out, stopping = FakeSession([1]), io.BytesIO(), threading.Event()
    stopping.set()
    helper.run(session, out, 1.0, stopping)
    assert _messages(out.getvalue()) == [(pc.STATE, 0, b"ended: stopped")]


# --- integration: real PipeWire -----------------------------------------------------------

needs_pipewire = pytest.mark.skipif(not os.environ.get("BRN_PIPEWIRE_TEST"),
                                    reason="needs PipeWire + WirePlumber + pipewiresink")


def _find_node(name, timeout=15.0):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        out = subprocess.run(["pw-dump"], capture_output=True, text=True).stdout
        for obj in json.loads(out or "[]"):
            props = (obj.get("info") or {}).get("props") or {}
            if obj.get("type") == "PipeWire:Interface:Node" and props.get("node.name") == name:
                return obj["id"]
        time.sleep(0.3)
    raise AssertionError(f"producer node {name} never appeared")


class Producer:
    """GStreamer videotestsrc -> pipewiresink (mode=provide): a Video/Source node."""

    def __init__(self, w, h, fmt="BGRx", framerate="10/1", crop=None):
        self.name = f"brn-test-{w}x{h}-{fmt}-{os.getpid()}-{time.monotonic_ns()}"
        caps = f"video/x-raw,format={fmt},width={w},height={h},framerate={framerate}"
        cropper = ["videocrop", *[f"{k}={v}" for k, v in crop.items()], "!"] if crop else []
        self.proc = subprocess.Popen([
            "gst-launch-1.0", "-q", "videotestsrc", "pattern=smpte", "is-live=true", "!",
            caps, "!", *cropper, "pipewiresink", "mode=provide",
            f"stream-properties=props,node.name={self.name},media.class=Video/Source",
        ])
        self.node_id = _find_node(self.name)

    def kill(self):
        if self.proc.poll() is None:
            self.proc.kill()
            self.proc.wait(10)


@pytest.fixture
def producers():
    made = []

    def make(*args, **kwargs):
        made.append(Producer(*args, **kwargs))
        return made[-1]

    yield make
    for p in made:
        p.kill()


@pytest.fixture
def captures():
    made = []

    def make(*args, **kwargs):
        made.append(pc.PipeWireCapture(*args, **kwargs))
        return made[-1]

    yield make
    for c in made:
        c.close()
        print(f"capture {c.nodes}: state={c.state!r} frames={c.frames}")


# SMPTE bars, top two thirds, left to right (videotestsrc draws them at 75%).
SMPTE = ["white", "yellow", "cyan", "green", "magenta", "red", "blue"]
HIGH, LOW = 150, 60


def _expect(color):
    r = color in ("white", "yellow", "magenta", "red")
    g = color in ("white", "yellow", "cyan", "green")
    b = color in ("white", "cyan", "magenta", "blue")
    return r, g, b


def assert_smpte(w, h, rgb, source=None, left=0, top=0):
    """Bars where videotestsrc drew them; `source`/`left`/`top` describe a crop of it."""
    assert len(rgb) == w * h * 3
    sw, sh = source or (w, h)
    for sy in (int(sh * 0.05), int(sh * 0.33), int(sh * 0.6)):
        for i, color in enumerate(SMPTE):
            x, y = int((i + 0.5) * sw / 7) - left, sy - top
            if not (0 <= x < w and 0 <= y < h):
                continue
            px = rgb[(y * w + x) * 3:(y * w + x) * 3 + 3]
            for value, on in zip(px, _expect(color), strict=True):
                assert (value > HIGH) if on else (value < LOW), \
                    f"pixel ({x},{y}) = {tuple(px)}, expected {color}"


def _first_frame(cap, node, timeout=30):
    assert cap.wait_for(lambda: cap.get_frame(node) is not None or cap.stopped, timeout), cap.state
    frame = cap.get_frame(node)
    assert frame is not None, cap.state
    return frame


@needs_pipewire
@pytest.mark.timeout(60)
@pytest.mark.parametrize("w,h,fmt", [
    (1920, 1080, "BGRx"),
    (5120, 1440, "BGRx"),   # super-wide monitor
    (1366, 768, "RGBx"),    # other channel order
    (1001, 601, "BGRA"),    # odd size
])
def test_frames_arrive_with_the_right_size_and_pixels(producers, captures, w, h, fmt):
    src = producers(w, h, fmt)
    cap = captures([src.node_id], interval=0.2)
    fw, fh, rgb = _first_frame(cap, src.node_id)
    assert (fw, fh) == (w, h)
    assert_smpte(fw, fh, rgb)
    cap.close()  # SIGTERM: the helper shuts PipeWire down and says so
    assert cap.state == "ended: stopped"
    assert cap.proc.returncode == 0


@needs_pipewire
@pytest.mark.timeout(60)
def test_one_helper_serves_several_monitors(producers, captures):
    a, b = producers(1280, 720), producers(800, 600, "RGBx")
    cap = captures([a.node_id, b.node_id], interval=0.2)
    assert _first_frame(cap, a.node_id)[:2] == (1280, 720)
    assert _first_frame(cap, b.node_id)[:2] == (800, 600)
    assert_smpte(*cap.get_frame(b.node_id))
    b.kill()  # one monitor gone: the whole session stops, the safe side
    assert cap.wait_for(lambda: cap.stopped, 20), cap.state
    assert cap.state == f"ended: source removed (node {b.node_id})"
    assert cap.get_frame(a.node_id) is None


@needs_pipewire
@pytest.mark.timeout(60)
def test_cropped_source(producers, captures):
    src = producers(1920, 1080, crop={"left": 101, "right": 60, "top": 21, "bottom": 30})
    cap = captures([src.node_id], interval=0.2)
    fw, fh, rgb = _first_frame(cap, src.node_id)
    assert (fw, fh) == (1920 - 161, 1080 - 51)
    assert_smpte(fw, fh, rgb, source=(1920, 1080), left=101, top=21)


@needs_pipewire
@pytest.mark.timeout(60)
def test_padded_rows_and_a_crop_region(captures):
    # Our own producer (tests/pipewire_producer.py): rows 52 bytes longer than the
    # pixels, and a crop region, as compositors may send. pipewiresink does neither.
    import numpy as np

    name = f"brn-test-padded-{os.getpid()}"
    w, h, (cx, cy, cw, ch) = 1001, 601, (13, 7, 640, 480)
    proc = subprocess.Popen([sys.executable, "-m", "tests.pipewire_producer", name,
                             str(w), str(h), "52", f"{cx},{cy},{cw},{ch}"],
                            stderr=subprocess.PIPE, text=True,
                            env={**os.environ, "PIPEWIRE_DEBUG": "3"})
    try:
        node = _find_node(name)
        cap = captures([node], interval=0.2)
        fw, fh, rgb = _first_frame(cap, node)
        y, x = np.mgrid[0:h, 0:w]
        full = np.stack([x & 255, y & 255, (x ^ y) & 255], axis=-1).astype(np.uint8)
        assert (fw, fh) == (cw, ch)
        assert rgb == full[cy:cy + ch, cx:cx + cw].tobytes()
    finally:
        print(subprocess.run(["pw-cli", "ls", "Link"], capture_output=True, text=True).stdout)
        proc.kill()
        print("producer:", proc.communicate(timeout=10)[1][-6000:])


@needs_pipewire
@pytest.mark.timeout(60)
def test_frames_are_throttled_to_the_interval(producers, captures):
    src = producers(1280, 720, framerate="30/1")
    cap = captures([src.node_id], interval=1.0)
    assert cap.wait_for(lambda: cap.frames >= 1, 30), cap.state
    start = cap.frames
    time.sleep(4)
    assert 2 <= cap.frames - start <= 6  # ~1 per second, not 30


@needs_pipewire
@pytest.mark.timeout(60)
def test_static_source_still_delivers_and_keeps_its_frame(producers, captures):
    # One frame every 5 s: like a compositor showing an unchanging screen.
    src = producers(1280, 720, framerate="1/5")
    cap = captures([src.node_id], interval=0.2)
    _first_frame(cap, src.node_id, timeout=20)
    time.sleep(2)  # no new frames meanwhile: the last one is still there and intact
    assert not cap.stopped
    assert_smpte(*cap.get_frame(src.node_id))


@needs_pipewire
@pytest.mark.timeout(60)
def test_killing_the_producer_ends_the_stream_cleanly(producers, captures):
    src = producers(1280, 720)
    cap = captures([src.node_id], interval=0.2)
    _first_frame(cap, src.node_id)
    src.kill()
    assert cap.wait_for(lambda: cap.stopped, 20), f"still {cap.state!r}"
    assert cap.state == f"ended: source removed (node {src.node_id})", cap.state
    assert cap.proc.wait(10) == 0  # the helper shut PipeWire down and exited normally


@needs_pipewire
@pytest.mark.timeout(60)
def test_a_crashing_helper_does_not_take_down_the_parent(producers, captures):
    src = producers(1280, 720)
    cap = captures([src.node_id], interval=0.2)
    _first_frame(cap, src.node_id)
    os.kill(cap.proc.pid, signal.SIGSEGV)  # what a ctypes mistake looks like
    assert cap.wait_for(lambda: cap.stopped, 30), cap.state
    assert cap.state == f"crashed: helper exit code {-signal.SIGSEGV}", cap.state
    assert cap.get_frame(src.node_id) is None


@needs_pipewire
@pytest.mark.timeout(60)
def test_reads_through_a_passed_in_fd_like_the_portal_gives(producers, captures):
    # The portal's OpenPipeWireRemote hands over a socket already connected to PipeWire;
    # here we connect one ourselves and pass it to the helper (pw_context_connect_fd).
    import socket

    src = producers(1920, 1080)
    sock = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    sock.connect(os.path.join(os.environ["XDG_RUNTIME_DIR"], "pipewire-0"))
    try:
        cap = captures([src.node_id], fd=sock.fileno(), interval=0.2)
        assert_smpte(*_first_frame(cap, src.node_id))
        src.kill()
        assert cap.wait_for(lambda: cap.stopped, 20), f"still {cap.state!r}"
        assert cap.state == f"ended: source removed (node {src.node_id})"
    finally:
        sock.close()
