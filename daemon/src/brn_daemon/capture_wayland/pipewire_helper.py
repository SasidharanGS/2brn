"""PipeWire frame reader over ctypes. Runs only in the helper process.

``python -m brn_daemon.capture_wayland.pipewire_helper --fd F --node N [--node M ...]``
connects to PipeWire through the fd the ScreenCast portal handed over, opens one input
stream per node (one per monitor), and writes frames and state changes to stdout in the
format described in ``pipewire_capture``. It calls the system ``libpipewire-0.3``
directly: no third-party PipeWire binding.

The helper ends (and says why) as soon as any stream ends: the portal session is all
monitors or nothing, and the daemon restarts it as a whole.
"""

from __future__ import annotations

import argparse
import contextlib
import ctypes
import os
import signal
import struct
import sys
import threading
import time
from typing import BinaryIO

from brn_daemon.capture_wayland import pipewire_pod as pod
from brn_daemon.capture_wayland.pipewire_capture import FRAME, HEADER, STATE

# --- libpipewire-0.3 structs (spa/buffer/buffer.h, pipewire/stream.h, ...) -------------


class SpaHook(ctypes.Structure):
    # struct spa_hook: spa_list link (2 ptrs), spa_callbacks cb (2 ptrs), removed, priv.
    _fields_ = [("_p", ctypes.c_void_p * 6)]


class SpaChunk(ctypes.Structure):
    _fields_ = [
        ("offset", ctypes.c_uint32),
        ("size", ctypes.c_uint32),
        ("stride", ctypes.c_int32),
        ("flags", ctypes.c_int32),
    ]


class SpaData(ctypes.Structure):
    _fields_ = [
        ("type", ctypes.c_uint32),
        ("flags", ctypes.c_uint32),
        ("fd", ctypes.c_int64),
        ("mapoffset", ctypes.c_uint32),
        ("maxsize", ctypes.c_uint32),
        ("data", ctypes.c_void_p),
        ("chunk", ctypes.POINTER(SpaChunk)),
    ]


class SpaMeta(ctypes.Structure):
    _fields_ = [("type", ctypes.c_uint32), ("size", ctypes.c_uint32), ("data", ctypes.c_void_p)]


class SpaBuffer(ctypes.Structure):
    _fields_ = [
        ("n_metas", ctypes.c_uint32),
        ("n_datas", ctypes.c_uint32),
        ("metas", ctypes.POINTER(SpaMeta)),
        ("datas", ctypes.POINTER(SpaData)),
    ]


class PwBuffer(ctypes.Structure):
    _fields_ = [
        ("buffer", ctypes.POINTER(SpaBuffer)),
        ("user_data", ctypes.c_void_p),
        ("size", ctypes.c_uint64),
    ]


VOID_CB = ctypes.CFUNCTYPE(None, ctypes.c_void_p)
STATE_CB = ctypes.CFUNCTYPE(None, ctypes.c_void_p, ctypes.c_int, ctypes.c_int, ctypes.c_char_p)
PARAM_CB = ctypes.CFUNCTYPE(None, ctypes.c_void_p, ctypes.c_uint32, ctypes.c_void_p)


class PwStreamEvents(ctypes.Structure):
    _fields_ = [
        ("version", ctypes.c_uint32),
        ("destroy", VOID_CB),
        ("state_changed", STATE_CB),
        ("control_info", ctypes.c_void_p),
        ("io_changed", ctypes.c_void_p),
        ("param_changed", PARAM_CB),
        ("add_buffer", ctypes.c_void_p),
        ("remove_buffer", ctypes.c_void_p),
        ("process", VOID_CB),
        ("drained", ctypes.c_void_p),
        ("command", ctypes.c_void_p),
        ("trigger_done", ctypes.c_void_p),
    ]


# pw_core_get_registry / pw_registry_add_listener are inline: they call through the
# method table of the object's `struct spa_interface`, so we do the same.
class SpaInterface(ctypes.Structure):
    _fields_ = [
        ("type", ctypes.c_char_p),
        ("version", ctypes.c_uint32),
        ("funcs", ctypes.c_void_p),
        ("data", ctypes.c_void_p),
    ]


GET_REGISTRY = ctypes.CFUNCTYPE(ctypes.c_void_p, ctypes.c_void_p, ctypes.c_uint32, ctypes.c_size_t)
ADD_LISTENER = ctypes.CFUNCTYPE(
    ctypes.c_int, ctypes.c_void_p, ctypes.c_void_p, ctypes.c_void_p, ctypes.c_void_p
)


class PwCoreMethods(ctypes.Structure):
    _fields_ = [
        ("version", ctypes.c_uint32),
        ("add_listener", ctypes.c_void_p),
        ("hello", ctypes.c_void_p),
        ("sync", ctypes.c_void_p),
        ("pong", ctypes.c_void_p),
        ("error", ctypes.c_void_p),
        ("get_registry", GET_REGISTRY),
    ]


class PwRegistryMethods(ctypes.Structure):
    _fields_ = [("version", ctypes.c_uint32), ("add_listener", ADD_LISTENER)]


GLOBAL_CB = ctypes.CFUNCTYPE(
    None,
    ctypes.c_void_p,
    ctypes.c_uint32,
    ctypes.c_uint32,
    ctypes.c_char_p,
    ctypes.c_uint32,
    ctypes.c_void_p,
)
GLOBAL_REMOVE_CB = ctypes.CFUNCTYPE(None, ctypes.c_void_p, ctypes.c_uint32)


class PwRegistryEvents(ctypes.Structure):
    _fields_ = [
        ("version", ctypes.c_uint32),
        ("global_", GLOBAL_CB),
        ("global_remove", GLOBAL_REMOVE_CB),
    ]


PW_VERSION_REGISTRY = 3
STATE_NAMES = {-1: "error", 0: "unconnected", 1: "connecting", 2: "paused", 3: "streaming"}
DIRECTION_INPUT = 0
FLAG_AUTOCONNECT, FLAG_MAP_BUFFERS, FLAG_DONT_RECONNECT = 1 << 0, 1 << 2, 1 << 7
META_HEADER_FLAG_CORRUPTED = 1 << 1
CHUNK_FLAG_CORRUPTED = 1 << 0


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
    bufs = [ctypes.create_string_buffer(p, len(p)) for p in pods]
    arr = (ctypes.c_void_p * len(bufs))(*[ctypes.addressof(b) for b in bufs])
    return arr, bufs


class _Stream:
    """One input stream on one node. Callbacks run on PipeWire's thread, loop lock held."""

    def __init__(self, session: Session, node: int) -> None:
        self.session = session
        self.node = node
        self.state = "connecting"
        self.latest: pod.RawFrame | None = None
        self.seq = 0
        self.format: tuple[int, int, int] | None = None
        self.ptr: int | None = None

    def connect(self) -> None:
        pw, keep = self.session.pw, self.session.keep
        props = pw.pw_properties_new_string(
            b"media.type=Video media.category=Capture media.role=Screen"
        )
        self.ptr = pw.pw_stream_new(self.session.core, b"2brn-capture", props)
        if not self.ptr:
            raise RuntimeError("could not create a PipeWire stream")
        events = PwStreamEvents(
            version=0,
            destroy=VOID_CB(),
            state_changed=STATE_CB(self._on_state),
            param_changed=PARAM_CB(self._on_param),
            process=VOID_CB(self._on_process),
        )
        hook = SpaHook()
        keep += [events, hook]
        pw.pw_stream_add_listener(self.ptr, ctypes.byref(hook), ctypes.byref(events), None)
        arr, bufs = _pod_array([pod.enum_format_pod()])
        keep += [arr, bufs]
        flags = FLAG_AUTOCONNECT | FLAG_MAP_BUFFERS | FLAG_DONT_RECONNECT
        res = pw.pw_stream_connect(self.ptr, DIRECTION_INPUT, self.node, flags, arr, len(bufs))
        if res < 0:
            raise RuntimeError(f"pw_stream_connect failed: {os.strerror(-res)}")

    def _on_state(self, _data, _old, new, error) -> None:
        name = STATE_NAMES.get(new, str(new))
        self.session.update(lambda: setattr(self, "state", name))
        if new in (-1, 0):  # error, or the server removed our stream (the source went away)
            reason = name + (f" ({error.decode(errors='replace')})" if error else "")
            self.session.end(f"stream {reason} (node {self.node})")

    def _on_param(self, _data, param_id, pod_ptr) -> None:
        if param_id != pod.PARAM_FORMAT or not pod_ptr:
            return
        size = struct.unpack("<I", ctypes.string_at(pod_ptr, 4))[0]
        fmt = pod.parse_video_format(ctypes.string_at(pod_ptr, 8 + size))
        if fmt is None or fmt[0] not in pod.CHANNELS:
            self.session.end(f"unsupported video format {fmt} (node {self.node})")
            return
        self.format = fmt
        arr, bufs = _pod_array(pod.stream_params_pods())
        self.session.keep += [arr, bufs]
        self.session.pw.pw_stream_update_params(self.ptr, arr, len(bufs))

    def _on_process(self, _data) -> None:
        pw = self.session.pw
        newest = None
        while buf := pw.pw_stream_dequeue_buffer(self.ptr):  # keep only the newest
            if newest:
                pw.pw_stream_queue_buffer(self.ptr, newest)
            newest = buf
        if not newest:
            return
        try:
            frame = self._copy(newest.contents.buffer.contents)
        finally:
            pw.pw_stream_queue_buffer(self.ptr, newest)
        if frame:

            def store() -> None:
                self.latest, self.seq = frame, self.seq + 1

            self.session.update(store)

    def _copy(self, buf: SpaBuffer) -> pod.RawFrame | None:
        """The buffer's visible pixels, or None when it holds no usable frame."""
        if not self.format or buf.n_datas < 1:
            return None
        crop = None
        for i in range(buf.n_metas):
            meta = buf.metas[i]
            if meta.type == pod.META_HEADER and meta.data:
                if ctypes.c_uint32.from_address(meta.data).value & META_HEADER_FLAG_CORRUPTED:
                    return None
            elif meta.type == pod.META_VIDEO_CROP and meta.data:
                crop = struct.unpack("<iiII", ctypes.string_at(meta.data, 16))
        d = buf.datas[0]
        if d.type not in (pod.DATA_MEMFD, pod.DATA_MEMPTR) or not d.data or not d.chunk:
            return None
        chunk = d.chunk.contents
        video_format, width, height = self.format
        stride = abs(chunk.stride) or width * 4
        offset = chunk.offset % max(d.maxsize, 1)
        # The last row's padding may be missing, so only the visible part must fit.
        if (
            chunk.flags & CHUNK_FLAG_CORRUPTED
            or chunk.size == 0
            or stride < width * 4
            or offset + stride * (height - 1) + width * 4 > d.maxsize
        ):
            return None  # e.g. a cursor-only update carries an empty chunk
        have = min(stride * height, d.maxsize - offset)
        data = ctypes.string_at(d.data + offset, have).ljust(stride * height, b"\0")
        return pod.RawFrame(data, video_format, width, height, stride, crop)


class Session:
    """One PipeWire connection with a stream per node."""

    def __init__(self, nodes: list[int], fd: int | None = None) -> None:
        self.fd = fd
        self.cond = threading.Condition()
        self.version = 0  # bumped on every change, so the main loop knows to look
        self.ended: str | None = None
        self.keep: list[object] = []  # ctypes callbacks and PODs PipeWire points at
        self.pw = _load_libpipewire()
        self.streams = {node: _Stream(self, node) for node in nodes}
        self.loop = self.context = self.core = self.registry = None

    def update(self, change) -> None:
        with self.cond:
            change()
            self.version += 1
            self.cond.notify_all()

    def end(self, reason: str) -> None:
        def mark() -> None:
            if self.ended is None:
                self.ended = reason

        self.update(mark)

    def _on_global_remove(self, _data, global_id) -> None:
        # A stream whose source vanished just sits "paused", so watch the nodes themselves.
        if global_id in self.streams:
            self.end(f"source removed (node {global_id})")

    def start(self) -> None:
        pw = self.pw
        pw.pw_init(None, None)
        self.loop = pw.pw_thread_loop_new(b"brn-pipewire", None)
        self.context = pw.pw_context_new(pw.pw_thread_loop_get_loop(self.loop), None, 0)
        if not self.loop or not self.context or pw.pw_thread_loop_start(self.loop) != 0:
            raise RuntimeError("could not start the PipeWire thread")
        pw.pw_thread_loop_lock(self.loop)
        try:
            if self.fd is None:
                self.core = pw.pw_context_connect(self.context, None, 0)
            else:
                self.core = pw.pw_context_connect_fd(self.context, self.fd, None, 0)
            if not self.core:
                raise RuntimeError("could not connect to PipeWire")
            self._watch_registry()
            for stream in self.streams.values():
                stream.connect()
        finally:
            pw.pw_thread_loop_unlock(self.loop)

    def _watch_registry(self) -> None:
        assert self.core
        core = SpaInterface.from_address(self.core)
        self.registry = PwCoreMethods.from_address(core.funcs).get_registry(
            core.data, PW_VERSION_REGISTRY, 0
        )
        if not self.registry:
            raise RuntimeError("could not get the PipeWire registry")
        reg = SpaInterface.from_address(self.registry)
        events = PwRegistryEvents(
            version=0, global_=GLOBAL_CB(), global_remove=GLOBAL_REMOVE_CB(self._on_global_remove)
        )
        hook = SpaHook()
        self.keep += [events, hook]
        PwRegistryMethods.from_address(reg.funcs).add_listener(
            reg.data, ctypes.addressof(hook), ctypes.addressof(events), None
        )

    def stop(self) -> None:
        pw = self.pw
        if not self.loop:
            return
        pw.pw_thread_loop_lock(self.loop)
        if self.registry:
            pw.pw_proxy_destroy(self.registry)
        for stream in self.streams.values():
            if stream.ptr:
                pw.pw_stream_disconnect(stream.ptr)
                pw.pw_stream_destroy(stream.ptr)
        pw.pw_thread_loop_unlock(self.loop)
        pw.pw_thread_loop_stop(self.loop)
        if self.context:
            pw.pw_context_destroy(self.context)  # also disconnects the core
        pw.pw_thread_loop_destroy(self.loop)


# --- Helper process ----------------------------------------------------------------------


def _send(
    out: BinaryIO, kind: bytes, node: int, payload: bytes, width: int = 0, height: int = 0
) -> None:
    out.write(HEADER.pack(kind, node, width, height, len(payload)) + payload)
    out.flush()


def _die_with_parent() -> None:
    """Get SIGTERM when the daemon dies, so an idle helper never outlives it."""
    if sys.platform != "linux":
        return
    with contextlib.suppress(OSError, AttributeError):
        ctypes.CDLL(None, use_errno=True).prctl(1, signal.SIGTERM)  # PR_SET_PDEATHSIG


def run(session: Session, out: BinaryIO, interval: float, stopping: threading.Event) -> None:
    """Forward state changes and frames (each node at most once per ``interval``)."""
    nodes = list(session.streams)
    seen = -1
    sent_seq = dict.fromkeys(nodes, 0)
    sent_state = dict.fromkeys(nodes, "")
    next_due = dict.fromkeys(nodes, 0.0)
    timeout = 0.5
    while not stopping.is_set():
        with session.cond:
            session.cond.wait_for(lambda: session.version != seen, timeout)
            seen = session.version
            ended = session.ended
            states = {n: s.state for n, s in session.streams.items()}
            frames = {n: (s.seq, s.latest) for n, s in session.streams.items()}
        for node, state in states.items():
            if state != sent_state[node]:
                _send(out, STATE, node, state.encode())
                sent_state[node] = state
        if ended:
            _send(out, STATE, 0, f"ended: {ended}".encode())
            return
        now = time.monotonic()
        pending = []
        for node, (seq, frame) in frames.items():
            if not frame or seq == sent_seq[node]:
                continue
            if now < next_due[node]:  # throttled: send it when due (trailing edge)
                pending.append(next_due[node] - now)
                continue
            width, height, rgb = pod.to_rgb(frame)
            _send(out, FRAME, node, rgb, width, height)
            sent_seq[node], next_due[node] = seq, now + interval
        timeout = max(0.01, min([0.5, *pending]))
    _send(out, STATE, 0, b"ended: stopped")


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="pipewire_helper")
    ap.add_argument("--node", type=int, action="append", required=True)
    ap.add_argument("--fd", type=int)
    ap.add_argument("--interval", type=float, default=1.0, help="min seconds between frames")
    args = ap.parse_args(argv)
    out = sys.stdout.buffer
    stopping = threading.Event()
    signal.signal(signal.SIGTERM, lambda *_: stopping.set())
    _die_with_parent()
    session = None
    try:
        session = Session(args.node, args.fd)
        session.start()
        run(session, out, args.interval, stopping)
    except (OSError, RuntimeError) as e:  # no libpipewire, no connection, or a closed pipe
        with contextlib.suppress(OSError):
            _send(out, STATE, 0, f"ended: {e}".encode())
        return 0 if isinstance(e, BrokenPipeError) else 1
    finally:
        if session:
            session.stop()
    return 0


if __name__ == "__main__":
    sys.exit(main())
