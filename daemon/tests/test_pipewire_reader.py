"""Spike #297: our own PipeWire frame reader.

The unit tests run everywhere. The integration tests need a running PipeWire +
WirePlumber and GStreamer's pipewiresink as the producer; they run only when
BRN_PIPEWIRE_TEST=1 (the spike-pipewire workflow sets it up).
"""

import json
import os
import struct
import subprocess
import time

import pytest

from brn_daemon import pipewire_reader as pr

# --- unit: POD building / parsing ---------------------------------------------------


def test_enum_format_pod_is_well_formed_and_parses_to_its_defaults():
    pod = pr.enum_format_pod()
    size, type_ = struct.unpack_from("<II", pod)
    assert type_ == pr.T_OBJECT
    assert len(pod) == 8 + size + (-size % 8)
    assert len(pod) % 8 == 0
    assert pr.parse_video_format(pod) == (pr.VIDEO_BGRX, 1920, 1080)


def test_parse_fixed_format():
    pod = pr._object(pr.OBJ_FORMAT, pr.PARAM_FORMAT, [
        (pr.FORMAT_MEDIA_TYPE, pr._id(pr.MEDIA_TYPE_VIDEO)),
        (pr.FORMAT_VIDEO_FORMAT, pr._id(pr.VIDEO_RGBA)),
        (pr.FORMAT_VIDEO_SIZE, pr._pod(pr.T_RECTANGLE, struct.pack("<II", 5120, 1440))),
    ])
    assert pr.parse_video_format(pod) == (pr.VIDEO_RGBA, 5120, 1440)


def test_parse_rejects_non_video_pod():
    assert pr.parse_video_format(pr._int(3)) is None
    assert pr.parse_video_format(pr.buffers_pod()) is None


# --- unit: pixel conversion ---------------------------------------------------------


def _frame(fmt, w, h, stride, pixel_at, crop=None):
    rows = []
    for y in range(h):
        row = b"".join(bytes(pixel_at(x, y)) for x in range(w))
        rows.append(row + b"\xee" * (stride - len(row)))  # padding must be ignored
    return pr.RawFrame(b"".join(rows), fmt, w, h, stride, crop)


@pytest.mark.parametrize("fmt,order", [(pr.VIDEO_BGRX, "bgr"), (pr.VIDEO_BGRA, "bgr"),
                                       (pr.VIDEO_RGBX, "rgb"), (pr.VIDEO_RGBA, "rgb")])
def test_to_rgb_channel_order_and_padded_stride(fmt, order):
    def rgb(x, y):
        return (x * 10 % 256, y * 20 % 256, (x + y) % 256)

    def raw(x, y):
        r, g, b = rgb(x, y)
        return (b, g, r, 255) if order == "bgr" else (r, g, b, 255)

    w, h = 7, 5  # odd width, stride padded well beyond w * 4
    frame = _frame(fmt, w, h, w * 4 + 12, raw)
    assert pr.to_rgb(frame) == (w, h, b"".join(bytes(rgb(x, y)) for y in range(h) for x in range(w)))


def test_to_rgb_applies_crop():
    frame = _frame(pr.VIDEO_RGBX, 6, 4, 32, lambda x, y: (x, y, 0, 0), crop=(1, 2, 3, 2))
    assert pr.to_rgb(frame) == (3, 2, bytes([1, 2, 0, 2, 2, 0, 3, 2, 0, 1, 3, 0, 2, 3, 0, 3, 3, 0]))


def test_to_rgb_ignores_out_of_bounds_crop():
    frame = _frame(pr.VIDEO_RGBX, 2, 2, 8, lambda x, y: (1, 2, 3, 4), crop=(1, 1, 5, 5))
    assert pr.to_rgb(frame)[:2] == (2, 2)


# --- unit: helper process boundary ----------------------------------------------------


def test_capture_reports_a_clear_state_when_pipewire_is_missing():
    if os.environ.get("BRN_PIPEWIRE_TEST"):
        pytest.skip("PipeWire is available here")
    cap = pr.PipeWireCapture(node_id=1)
    try:
        # Without libpipewire (macOS/Windows), or without a daemon, the helper says why.
        assert cap.wait_for(lambda: cap.stopped, 20)
        assert cap.state.startswith("ended")
        assert cap.frame is None
    finally:
        cap.close()


# --- integration: real PipeWire ---------------------------------------------------------

needs_pipewire = pytest.mark.skipif(not os.environ.get("BRN_PIPEWIRE_TEST"),
                                    reason="needs PipeWire + WirePlumber + pipewiresink")


def _find_node(name: str, timeout: float = 15.0) -> int:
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
        # videocrop either copies or passes a crop region downstream (a padded stride).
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
        p = Producer(*args, **kwargs)
        made.append(p)
        return p

    yield make
    for p in made:
        p.kill()


@pytest.fixture
def captures():
    made = []

    def make(*args, **kwargs):
        c = pr.PipeWireCapture(*args, **kwargs)
        made.append(c)
        return c

    yield make
    for c in made:
        c.close()
        print(f"capture node={c.proc.args}: state={c.state!r} frames={c.frames}")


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
            for value, on in zip(px, _expect(color)):
                assert (value > HIGH) if on else (value < LOW), \
                    f"pixel ({x},{y}) = {tuple(px)}, expected {color}"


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
    cap = captures(src.node_id, interval=0.2)
    assert cap.wait_for(lambda: cap.frame is not None or cap.stopped, 30), cap.state
    assert cap.frame is not None, cap.state
    fw, fh, rgb = cap.frame
    assert (fw, fh) == (w, h)
    assert_smpte(fw, fh, rgb)
    cap.close()  # SIGTERM: the helper shuts PipeWire down and says so
    assert cap.state == "ended: stopped"
    assert cap.proc.returncode == 0


@needs_pipewire
@pytest.mark.timeout(60)
def test_cropped_source(producers, captures):
    src = producers(1920, 1080, crop={"left": 101, "right": 60, "top": 21, "bottom": 30})
    cap = captures(src.node_id, interval=0.2)
    assert cap.wait_for(lambda: cap.frame is not None or cap.stopped, 30), cap.state
    assert cap.frame is not None, cap.state
    fw, fh, rgb = cap.frame
    assert (fw, fh) == (1920 - 161, 1080 - 51)
    assert_smpte(fw, fh, rgb, source=(1920, 1080), left=101, top=21)


@needs_pipewire
@pytest.mark.timeout(60)
def test_frames_are_throttled_to_the_interval(producers, captures):
    src = producers(1280, 720, framerate="30/1")
    cap = captures(src.node_id, interval=1.0)
    assert cap.wait_for(lambda: cap.frames >= 1, 30), cap.state
    start = cap.frames
    time.sleep(4)
    assert 2 <= cap.frames - start <= 6  # ~1 per second, not 30


@needs_pipewire
@pytest.mark.timeout(60)
def test_static_source_still_delivers_and_keeps_its_frame(producers, captures):
    # One frame every 5 s: like a compositor showing an unchanging screen.
    src = producers(1280, 720, framerate="1/5")
    cap = captures(src.node_id, interval=0.2)
    assert cap.wait_for(lambda: cap.frame is not None or cap.stopped, 20), cap.state
    assert cap.frame is not None
    time.sleep(2)  # no new frames meanwhile: the last one is still there and intact
    assert cap.frame is not None and not cap.stopped
    assert_smpte(*cap.frame)


@needs_pipewire
@pytest.mark.timeout(60)
def test_killing_the_producer_ends_the_stream_cleanly(producers, captures):
    src = producers(1280, 720)
    cap = captures(src.node_id, interval=0.2)
    assert cap.wait_for(lambda: cap.frame is not None, 30), cap.state
    src.kill()
    assert cap.wait_for(lambda: cap.stopped, 20), f"still {cap.state!r}"
    assert cap.state == "ended: source removed", cap.state
    assert cap.proc.wait(10) == 0  # the helper shut PipeWire down and exited normally


@needs_pipewire
@pytest.mark.timeout(60)
def test_a_crashing_helper_does_not_take_down_the_parent(producers, captures):
    src = producers(1280, 720)
    cap = captures(src.node_id, interval=0.2, extra_args=("--crash-after-frames", "1"))
    assert cap.wait_for(lambda: cap.stopped, 30), cap.state
    assert cap.state.startswith("crashed"), cap.state
    assert cap.proc.returncode < 0  # killed by a signal (SIGSEGV)
    assert cap.frame is not None  # what arrived before the crash is kept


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
        cap = captures(src.node_id, fd=sock.fileno(), interval=0.2)
        assert cap.wait_for(lambda: cap.frame is not None or cap.stopped, 30), cap.state
        assert cap.frame is not None, cap.state
        assert_smpte(*cap.frame)
        src.kill()
        assert cap.wait_for(lambda: cap.stopped, 20), f"still {cap.state!r}"
        assert cap.state == "ended: source removed"
    finally:
        sock.close()
