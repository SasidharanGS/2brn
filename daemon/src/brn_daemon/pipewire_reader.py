"""Read screen frames from a PipeWire video node with our own code (spike for #297).

On Wayland the ScreenCast portal hands 2brn a PipeWire fd and one node id per monitor.
This module reads frames from such a node by calling the system ``libpipewire-0.3``
through ctypes: no third-party PipeWire binding.

A mistake in ctypes code can segfault, so the PipeWire side runs in a helper process
(``python -m brn_daemon.pipewire_reader --node N [--fd F]``). The helper writes framed
messages to stdout; :class:`PipeWireCapture` (in the daemon) starts it, keeps the
latest frame, and treats a helper crash as "capture stopped".

Wire format, helper -> parent, each message: ``<4sIII`` = kind, a, b, payload length,
then the payload.
- ``FRAM``: a = width, b = height, payload = RGB bytes (width * height * 3).
- ``STAT``: payload = UTF-8 state text ("connecting", "streaming", "ended: ...").
"""

from __future__ import annotations

import argparse
import ctypes
import os
import signal
import struct
import subprocess
import sys
import threading
import time
from dataclasses import dataclass

# --- SPA POD building -------------------------------------------------------------
# The C helpers (spa_pod_builder_add_object, SPA_POD_CHOICE_*) are inline functions
# and macros, not exported symbols, so we build the binary layout by hand. A POD is
# {uint32 size, uint32 type} + body, padded to 8 bytes; size excludes the padding.

T_ID, T_INT, T_RECTANGLE, T_FRACTION, T_CHOICE, T_OBJECT = 3, 4, 10, 11, 19, 15
OBJ_FORMAT, OBJ_PARAM_BUFFERS, OBJ_PARAM_META = 0x40003, 0x40004, 0x40005
PARAM_ENUM_FORMAT, PARAM_FORMAT, PARAM_BUFFERS, PARAM_META = 3, 4, 5, 6
CHOICE_RANGE, CHOICE_ENUM = 1, 3

FORMAT_MEDIA_TYPE, FORMAT_MEDIA_SUBTYPE = 1, 2
FORMAT_VIDEO_FORMAT, FORMAT_VIDEO_SIZE, FORMAT_VIDEO_MAX_FRAMERATE = 0x20001, 0x20003, 0x20005
MEDIA_TYPE_VIDEO, MEDIA_SUBTYPE_RAW = 2, 1

VIDEO_RGBX, VIDEO_BGRX, VIDEO_RGBA, VIDEO_BGRA = 7, 8, 11, 12
# Byte offsets of R, G, B within one 4-byte pixel, per accepted format.
CHANNELS = {VIDEO_RGBX: (0, 1, 2), VIDEO_RGBA: (0, 1, 2), VIDEO_BGRX: (2, 1, 0), VIDEO_BGRA: (2, 1, 0)}

BUFFERS_DATATYPE = 6
META_TYPE, META_SIZE = 1, 2
META_HEADER, META_VIDEO_CROP = 1, 2
DATA_MEMPTR, DATA_MEMFD = 1, 2
META_HEADER_FLAG_CORRUPTED = 1 << 1
CHUNK_FLAG_CORRUPTED = 1 << 0


def _pod(type_: int, body: bytes) -> bytes:
    return struct.pack("<II", len(body), type_) + body + b"\0" * (-len(body) % 8)


def _id(v: int) -> bytes:
    return _pod(T_ID, struct.pack("<I", v))


def _int(v: int) -> bytes:
    return _pod(T_INT, struct.pack("<i", v))


def _choice(kind: int, child_type: int, fmt: str, *values: tuple[int, ...] | int) -> bytes:
    """A Choice POD. For Enum the first value is the default; Range is default, min, max."""
    packed = b"".join(struct.pack("<" + fmt, *(v if isinstance(v, tuple) else (v,))) for v in values)
    return _pod(T_CHOICE, struct.pack("<IIII", kind, 0, struct.calcsize("<" + fmt), child_type) + packed)


def _object(obj_type: int, param_id: int, props: list[tuple[int, bytes]]) -> bytes:
    body = struct.pack("<II", obj_type, param_id)
    body += b"".join(struct.pack("<II", key, 0) + value for key, value in props)
    return _pod(T_OBJECT, body)


def enum_format_pod() -> bytes:
    """Raw video in a 4-byte RGB layout, any size, at most 1 frame per second."""
    return _object(OBJ_FORMAT, PARAM_ENUM_FORMAT, [
        (FORMAT_MEDIA_TYPE, _id(MEDIA_TYPE_VIDEO)),
        (FORMAT_MEDIA_SUBTYPE, _id(MEDIA_SUBTYPE_RAW)),
        (FORMAT_VIDEO_FORMAT, _choice(CHOICE_ENUM, T_ID, "I",
                                      VIDEO_BGRX, VIDEO_BGRX, VIDEO_RGBX, VIDEO_BGRA, VIDEO_RGBA)),
        (FORMAT_VIDEO_SIZE, _choice(CHOICE_RANGE, T_RECTANGLE, "II",
                                    (1920, 1080), (1, 1), (16384, 16384))),
        # Lets a compositor throttle to 1 fps; it still sends the last change.
        (FORMAT_VIDEO_MAX_FRAMERATE, _choice(CHOICE_RANGE, T_FRACTION, "II",
                                             (1, 1), (0, 1), (1, 1))),
    ])


def buffers_pod() -> bytes:
    """Shared-memory buffers only: we never ask for (or can read) DMA-BUF."""
    return _object(OBJ_PARAM_BUFFERS, PARAM_BUFFERS, [
        (BUFFERS_DATATYPE, _int((1 << DATA_MEMFD) | (1 << DATA_MEMPTR))),
    ])


def meta_pod(meta_type: int, size: int) -> bytes:
    return _object(OBJ_PARAM_META, PARAM_META, [(META_TYPE, _id(meta_type)), (META_SIZE, _int(size))])


def parse_video_format(pod: bytes) -> tuple[int, int, int] | None:
    """(spa video format, width, height) from a negotiated Format POD, or None."""
    size, type_ = struct.unpack_from("<II", pod)
    if type_ != T_OBJECT:
        return None
    values: dict[int, tuple[int, bytes]] = {}
    off, end = 16, 8 + size
    while off + 16 <= end:
        key, _flags, vsize, vtype = struct.unpack_from("<IIII", pod, off)
        body = pod[off + 16: off + 16 + vsize]
        if vtype == T_CHOICE:  # a fixated value can still arrive wrapped in a Choice
            _kind, _cflags, csize, vtype = struct.unpack_from("<IIII", body)
            body = body[16: 16 + csize]
        values[key] = (vtype, body)
        off += 16 + vsize + (-vsize % 8)
    fmt, rect = values.get(FORMAT_VIDEO_FORMAT), values.get(FORMAT_VIDEO_SIZE)
    if not fmt or not rect or fmt[0] != T_ID or rect[0] != T_RECTANGLE:
        return None
    (video_format,) = struct.unpack_from("<I", fmt[1])
    width, height = struct.unpack_from("<II", rect[1])
    return video_format, width, height


# --- Pixel conversion (pure: unit-tested without PipeWire) ---------------------------


@dataclass
class RawFrame:
    data: bytes
    video_format: int
    width: int
    height: int
    stride: int
    crop: tuple[int, int, int, int] | None = None  # x, y, width, height


def to_rgb(frame: RawFrame) -> tuple[int, int, bytes]:
    """Packed RGB from a 4-byte-per-pixel frame, honouring stride and the crop region."""
    import numpy as np

    w, h = frame.width, frame.height
    stride = frame.stride or w * 4
    rows = np.frombuffer(frame.data, np.uint8, count=stride * h).reshape(h, stride)
    pixels = rows[:, : w * 4].reshape(h, w, 4)
    if frame.crop:
        x, y, cw, ch = frame.crop
        if cw and ch and x + cw <= w and y + ch <= h:
            pixels = pixels[y: y + ch, x: x + cw]
    rgb = pixels[:, :, list(CHANNELS[frame.video_format])]
    return rgb.shape[1], rgb.shape[0], np.ascontiguousarray(rgb).tobytes()


# --- libpipewire-0.3 via ctypes ------------------------------------------------------


class SpaHook(ctypes.Structure):
    # struct spa_hook: spa_list link (2 ptrs), spa_callbacks cb (2 ptrs), removed, priv.
    _fields_ = [("_p", ctypes.c_void_p * 6)]


class SpaChunk(ctypes.Structure):
    _fields_ = [("offset", ctypes.c_uint32), ("size", ctypes.c_uint32),
                ("stride", ctypes.c_int32), ("flags", ctypes.c_int32)]


class SpaData(ctypes.Structure):
    _fields_ = [("type", ctypes.c_uint32), ("flags", ctypes.c_uint32), ("fd", ctypes.c_int64),
                ("mapoffset", ctypes.c_uint32), ("maxsize", ctypes.c_uint32),
                ("data", ctypes.c_void_p), ("chunk", ctypes.POINTER(SpaChunk))]


class SpaMeta(ctypes.Structure):
    _fields_ = [("type", ctypes.c_uint32), ("size", ctypes.c_uint32), ("data", ctypes.c_void_p)]


class SpaBuffer(ctypes.Structure):
    _fields_ = [("n_metas", ctypes.c_uint32), ("n_datas", ctypes.c_uint32),
                ("metas", ctypes.POINTER(SpaMeta)), ("datas", ctypes.POINTER(SpaData))]


class PwBuffer(ctypes.Structure):
    _fields_ = [("buffer", ctypes.POINTER(SpaBuffer)), ("user_data", ctypes.c_void_p),
                ("size", ctypes.c_uint64)]


VOID_CB = ctypes.CFUNCTYPE(None, ctypes.c_void_p)
STATE_CB = ctypes.CFUNCTYPE(None, ctypes.c_void_p, ctypes.c_int, ctypes.c_int, ctypes.c_char_p)
PARAM_CB = ctypes.CFUNCTYPE(None, ctypes.c_void_p, ctypes.c_uint32, ctypes.c_void_p)


class PwStreamEvents(ctypes.Structure):
    _fields_ = [("version", ctypes.c_uint32), ("destroy", VOID_CB), ("state_changed", STATE_CB),
                ("control_info", ctypes.c_void_p), ("io_changed", ctypes.c_void_p),
                ("param_changed", PARAM_CB), ("add_buffer", ctypes.c_void_p),
                ("remove_buffer", ctypes.c_void_p), ("process", VOID_CB),
                ("drained", ctypes.c_void_p), ("command", ctypes.c_void_p),
                ("trigger_done", ctypes.c_void_p)]


# pw_core_get_registry / pw_registry_add_listener are inline: they call through the
# method table of the object's `struct spa_interface`, so we do the same.
class SpaInterface(ctypes.Structure):
    _fields_ = [("type", ctypes.c_char_p), ("version", ctypes.c_uint32),
                ("funcs", ctypes.c_void_p), ("data", ctypes.c_void_p)]


GET_REGISTRY = ctypes.CFUNCTYPE(ctypes.c_void_p, ctypes.c_void_p, ctypes.c_uint32, ctypes.c_size_t)
ADD_LISTENER = ctypes.CFUNCTYPE(ctypes.c_int, ctypes.c_void_p, ctypes.c_void_p, ctypes.c_void_p,
                                ctypes.c_void_p)


class PwCoreMethods(ctypes.Structure):
    _fields_ = [("version", ctypes.c_uint32), ("add_listener", ctypes.c_void_p),
                ("hello", ctypes.c_void_p), ("sync", ctypes.c_void_p), ("pong", ctypes.c_void_p),
                ("error", ctypes.c_void_p), ("get_registry", GET_REGISTRY)]


class PwRegistryMethods(ctypes.Structure):
    _fields_ = [("version", ctypes.c_uint32), ("add_listener", ADD_LISTENER)]


GLOBAL_CB = ctypes.CFUNCTYPE(None, ctypes.c_void_p, ctypes.c_uint32, ctypes.c_uint32,
                             ctypes.c_char_p, ctypes.c_uint32, ctypes.c_void_p)
GLOBAL_REMOVE_CB = ctypes.CFUNCTYPE(None, ctypes.c_void_p, ctypes.c_uint32)


class PwRegistryEvents(ctypes.Structure):
    _fields_ = [("version", ctypes.c_uint32), ("global_", GLOBAL_CB),
                ("global_remove", GLOBAL_REMOVE_CB)]


PW_VERSION_REGISTRY = 3
STATE_NAMES = {-1: "error", 0: "unconnected", 1: "connecting", 2: "paused", 3: "streaming"}
DIRECTION_INPUT = 0
FLAG_AUTOCONNECT, FLAG_MAP_BUFFERS, FLAG_DONT_RECONNECT = 1 << 0, 1 << 2, 1 << 7
PW_ID_ANY = 0xFFFFFFFF


def _load_libpipewire() -> ctypes.CDLL:
    lib = ctypes.CDLL("libpipewire-0.3.so.0")
    p, u32 = ctypes.c_void_p, ctypes.c_uint32
    sigs: dict[str, tuple[list, object]] = {
        "pw_init": ([p, p], None),
        "pw_thread_loop_new": ([ctypes.c_char_p, p], p),
        "pw_thread_loop_get_loop": ([p], p),
        "pw_thread_loop_start": ([p], ctypes.c_int),
        "pw_thread_loop_stop": ([p], None),
        "pw_thread_loop_lock": ([p], None),
        "pw_thread_loop_unlock": ([p], None),
        "pw_thread_loop_destroy": ([p], None),
        "pw_context_new": ([p, p, ctypes.c_size_t], p),
        "pw_context_destroy": ([p], None),
        "pw_context_connect": ([p, p, ctypes.c_size_t], p),
        "pw_context_connect_fd": ([p, ctypes.c_int, p, ctypes.c_size_t], p),
        "pw_properties_new_string": ([ctypes.c_char_p], p),
        "pw_stream_new": ([p, ctypes.c_char_p, p], p),
        "pw_stream_add_listener": ([p, p, p, p], None),
        "pw_stream_connect": ([p, ctypes.c_int, u32, ctypes.c_int, p, u32], ctypes.c_int),
        "pw_stream_update_params": ([p, p, u32], ctypes.c_int),
        "pw_stream_dequeue_buffer": ([p], ctypes.POINTER(PwBuffer)),
        "pw_stream_queue_buffer": ([p, ctypes.POINTER(PwBuffer)], ctypes.c_int),
        "pw_stream_disconnect": ([p], ctypes.c_int),
        "pw_stream_destroy": ([p], None),
        "pw_proxy_destroy": ([p], None),
    }
    for name, (args, res) in sigs.items():
        fn = getattr(lib, name)
        fn.argtypes, fn.restype = args, res
    return lib


def _pod_array(pods: list[bytes]) -> tuple[ctypes.Array, list[ctypes.Array]]:
    """A `const struct spa_pod **` for pods, plus the buffers that must stay alive."""
    bufs = [ctypes.create_string_buffer(pod, len(pod)) for pod in pods]
    arr = (ctypes.c_void_p * len(bufs))(*[ctypes.addressof(b) for b in bufs])
    return arr, bufs


class PipeWireReader:
    """Consume one PipeWire video node. Runs in the helper process only."""

    def __init__(self, node_id: int, fd: int | None = None) -> None:
        self.node_id = node_id
        self.fd = fd
        self.cond = threading.Condition()
        self.state = "connecting"
        self.latest: RawFrame | None = None
        self.seq = 0
        self._format: tuple[int, int, int] | None = None
        self._keep: list[object] = []  # ctypes callbacks and PODs PipeWire points at
        self.pw = _load_libpipewire()

    # Callbacks run on PipeWire's thread, with its loop lock held.

    def _on_state(self, _data, _old, new, error) -> None:
        name = STATE_NAMES.get(new, str(new))
        if new in (-1, 0):  # error, or the server removed our node (the source went away)
            name = f"ended: {name}" + (f" ({error.decode()})" if error else "")
        self._set_state(name)

    def _on_global_remove(self, _data, global_id) -> None:
        # A stream whose source vanished just sits "paused", so watch the node itself.
        if global_id == self.node_id:
            self._set_state("ended: source removed")

    def _on_param(self, _data, param_id, pod_ptr) -> None:
        if param_id != PARAM_FORMAT or not pod_ptr:
            return
        size = struct.unpack("<I", ctypes.string_at(pod_ptr, 4))[0]
        fmt = parse_video_format(ctypes.string_at(pod_ptr, 8 + size))
        if fmt is None or fmt[0] not in CHANNELS:
            self._set_state(f"ended: unsupported format {fmt}")
            return
        self._format = fmt
        arr, bufs = _pod_array([buffers_pod(), meta_pod(META_HEADER, 32), meta_pod(META_VIDEO_CROP, 16)])
        self._keep += [arr, bufs]
        self.pw.pw_stream_update_params(self.stream, arr, len(bufs))

    def _on_process(self, _data) -> None:
        newest = None
        while buf := self.pw.pw_stream_dequeue_buffer(self.stream):  # keep only the newest
            if newest:
                self.pw.pw_stream_queue_buffer(self.stream, newest)
            newest = buf
        if not newest:
            return
        try:
            frame = self._copy(newest.contents.buffer.contents)
        finally:
            self.pw.pw_stream_queue_buffer(self.stream, newest)
        if frame:
            with self.cond:
                self.latest, self.seq = frame, self.seq + 1
                self.cond.notify_all()

    def _copy(self, buf: SpaBuffer) -> RawFrame | None:
        if not self._format or buf.n_datas < 1:
            return None
        crop = None
        for i in range(buf.n_metas):
            meta = buf.metas[i]
            if meta.type == META_HEADER and meta.data:
                if ctypes.c_uint32.from_address(meta.data).value & META_HEADER_FLAG_CORRUPTED:
                    return None
            elif meta.type == META_VIDEO_CROP and meta.data:
                x, y, w, h = struct.unpack("<iiII", ctypes.string_at(meta.data, 16))
                crop = (x, y, w, h)
        d = buf.datas[0]
        if d.type not in (DATA_MEMFD, DATA_MEMPTR) or not d.data or not d.chunk:
            return None
        chunk = d.chunk.contents
        video_format, width, height = self._format
        stride = abs(chunk.stride) or width * 4
        offset = chunk.offset % max(d.maxsize, 1)
        # The last row's padding may be missing, so only the visible part must fit.
        if (chunk.flags & CHUNK_FLAG_CORRUPTED or chunk.size == 0 or stride < width * 4
                or offset + stride * (height - 1) + width * 4 > d.maxsize):
            return None  # e.g. a cursor-only update carries an empty chunk
        have = min(stride * height, d.maxsize - offset)
        data = ctypes.string_at(d.data + offset, have).ljust(stride * height, b"\0")
        if not self.seq:  # what the producer actually sent, for diagnosis
            print(f"pipewire_reader: format={video_format} {width}x{height} stride={stride} "
                  f"crop={crop} data_type={d.type} chunk_size={chunk.size}", file=sys.stderr)
        return RawFrame(data, video_format, width, height, stride, crop)

    def _set_state(self, state: str) -> None:
        with self.cond:
            self.state = state
            self.cond.notify_all()

    # Lifecycle, from the helper's main thread.

    def start(self) -> None:
        pw = self.pw
        pw.pw_init(None, None)
        self.loop = pw.pw_thread_loop_new(b"brn-pipewire", None)
        self.context = pw.pw_context_new(pw.pw_thread_loop_get_loop(self.loop), None, 0)
        if pw.pw_thread_loop_start(self.loop) != 0:
            raise RuntimeError("could not start the PipeWire thread")
        pw.pw_thread_loop_lock(self.loop)
        try:
            if self.fd is None:
                self.core = pw.pw_context_connect(self.context, None, 0)
            else:
                self.core = pw.pw_context_connect_fd(self.context, self.fd, None, 0)
            if not self.core:
                raise RuntimeError("could not connect to PipeWire")
            props = pw.pw_properties_new_string(
                b"media.type=Video media.category=Capture media.role=Screen")
            self.stream = pw.pw_stream_new(self.core, b"2brn-capture", props)
            events = PwStreamEvents(version=0, destroy=VOID_CB(), state_changed=STATE_CB(self._on_state),
                                    param_changed=PARAM_CB(self._on_param), process=VOID_CB(self._on_process))
            hook = SpaHook()
            self._keep += [events, hook]
            pw.pw_stream_add_listener(self.stream, ctypes.byref(hook), ctypes.byref(events), None)
            self._watch_registry()
            arr, bufs = _pod_array([enum_format_pod()])
            self._keep += [arr, bufs]
            flags = FLAG_AUTOCONNECT | FLAG_MAP_BUFFERS | FLAG_DONT_RECONNECT
            res = pw.pw_stream_connect(self.stream, DIRECTION_INPUT, self.node_id, flags, arr, len(bufs))
            if res < 0:
                raise RuntimeError(f"pw_stream_connect failed: {os.strerror(-res)}")
        finally:
            pw.pw_thread_loop_unlock(self.loop)

    def _watch_registry(self) -> None:
        core = SpaInterface.from_address(self.core)
        self.registry = PwCoreMethods.from_address(core.funcs).get_registry(
            core.data, PW_VERSION_REGISTRY, 0)
        reg = SpaInterface.from_address(self.registry)
        events = PwRegistryEvents(version=0, global_=GLOBAL_CB(),
                                  global_remove=GLOBAL_REMOVE_CB(self._on_global_remove))
        hook = SpaHook()
        self._keep += [events, hook]
        PwRegistryMethods.from_address(reg.funcs).add_listener(
            reg.data, ctypes.addressof(hook), ctypes.addressof(events), None)

    def stop(self) -> None:
        pw = self.pw
        pw.pw_thread_loop_lock(self.loop)
        pw.pw_proxy_destroy(self.registry)
        pw.pw_stream_disconnect(self.stream)
        pw.pw_stream_destroy(self.stream)
        pw.pw_thread_loop_unlock(self.loop)
        pw.pw_thread_loop_stop(self.loop)
        pw.pw_context_destroy(self.context)  # also disconnects the core
        pw.pw_thread_loop_destroy(self.loop)


# --- Helper process ------------------------------------------------------------------


HEADER = struct.Struct("<4sIII")


def _send(out, kind: bytes, a: int, b: int, payload: bytes) -> None:
    out.write(HEADER.pack(kind, a, b, len(payload)) + payload)
    out.flush()


def helper_main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--node", type=int, required=True)
    ap.add_argument("--fd", type=int)
    ap.add_argument("--interval", type=float, default=1.0, help="min seconds between frames sent")
    ap.add_argument("--crash-after-frames", type=int, default=0, help="test hook: segfault")
    args = ap.parse_args(argv)
    out = sys.stdout.buffer
    stopping = threading.Event()
    signal.signal(signal.SIGTERM, lambda *_: stopping.set())
    try:
        reader = PipeWireReader(args.node, args.fd)
        reader.start()
    except (OSError, RuntimeError) as e:
        _send(out, b"STAT", 0, 0, f"ended: {e}".encode())
        return 1
    sent_seq, sent_state, frames = 0, "", 0
    try:
        while not stopping.is_set():
            with reader.cond:  # a new frame or state; trailing edge, so the last change arrives
                if not reader.cond.wait_for(
                        lambda: reader.seq != sent_seq or reader.state != sent_state, 0.5):
                    continue
                frame, seq, state = reader.latest, reader.seq, reader.state
            if state != sent_state:
                _send(out, b"STAT", 0, 0, state.encode())
                sent_state = state
                if state.startswith("ended"):
                    break
            if frame and seq != sent_seq:
                w, h, rgb = to_rgb(frame)
                _send(out, b"FRAM", w, h, rgb)
                sent_seq, frames = seq, frames + 1
                if args.crash_after_frames and frames >= args.crash_after_frames:
                    ctypes.string_at(0)  # deliberate segfault
                time.sleep(args.interval)
        if stopping.is_set():
            _send(out, b"STAT", 0, 0, b"ended: stopped")
    except BrokenPipeError:
        pass
    finally:
        reader.stop()
    return 0


# --- Daemon side ---------------------------------------------------------------------


class PipeWireCapture:
    """Start the helper for one node and keep its latest frame. Never runs PipeWire code."""

    def __init__(self, node_id: int, fd: int | None = None, interval: float = 1.0,
                 extra_args: tuple[str, ...] = ()) -> None:
        cmd = [sys.executable, "-m", "brn_daemon.pipewire_reader", "--node", str(node_id),
               "--interval", str(interval), *extra_args]
        if fd is not None:
            cmd += ["--fd", str(fd)]
        self.proc = subprocess.Popen(cmd, stdout=subprocess.PIPE,
                                     pass_fds=(fd,) if fd is not None else ())
        self.cond = threading.Condition()
        self.state = "starting"
        self.frame: tuple[int, int, bytes] | None = None
        self.frames = 0
        self._thread = threading.Thread(target=self._read, daemon=True)
        self._thread.start()

    def _read(self) -> None:
        stdout = self.proc.stdout
        assert stdout is not None
        while (head := stdout.read(HEADER.size)) and len(head) == HEADER.size:
            kind, a, b, n = HEADER.unpack(head)
            payload = stdout.read(n)
            with self.cond:
                if kind == b"FRAM":
                    self.frame, self.frames = (a, b, payload), self.frames + 1
                elif kind == b"STAT":
                    self.state = payload.decode()
                self.cond.notify_all()
        code = self.proc.wait()
        with self.cond:
            if not self.state.startswith("ended"):
                self.state = f"crashed: helper exit code {code}" if code else "ended: helper exited"
            self.cond.notify_all()

    @property
    def stopped(self) -> bool:
        return self.state.startswith(("ended", "crashed"))

    def wait_for(self, predicate, timeout: float) -> bool:
        with self.cond:
            return self.cond.wait_for(predicate, timeout)

    def close(self) -> None:
        if self.proc.poll() is None:
            self.proc.terminate()
            try:
                self.proc.wait(5)
            except subprocess.TimeoutExpired:
                self.proc.kill()
        self._thread.join(5)


if __name__ == "__main__":
    sys.exit(helper_main())
