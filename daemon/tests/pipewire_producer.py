"""A tiny PipeWire video source for the integration tests: padded rows and a crop region.

GStreamer's pipewiresink always sends rows exactly width * 4 bytes apart and a zero
crop, but compositors can pad rows and crop (a region of a larger buffer). This
producer does both, so the reader's stride and crop handling is tested against real
PipeWire, not only in unit tests.

    python -m tests.pipewire_producer NAME WIDTH HEIGHT PAD X,Y,W,H

Pixel (x, y) of the full buffer is BGRx for RGB = expected_rgb(x, y). Linux + PipeWire.
"""

import ctypes
import struct
import sys
import time

from brn_daemon.capture_wayland import pipewire_helper as h
from brn_daemon.capture_wayland import pipewire_pod as pod

FORMAT_VIDEO_FRAMERATE = 0x20004
BUFFERS_BUFFERS, BUFFERS_BLOCKS, BUFFERS_SIZE, BUFFERS_STRIDE = 1, 2, 3, 4
DIRECTION_OUTPUT = 1
FLAG_DRIVER = 1 << 1
PW_ID_ANY = 0xFFFFFFFF


def expected_rgb(width: int, height: int):
    import numpy as np

    y, x = np.mgrid[0:height, 0:width]
    return np.stack([x & 255, y & 255, (x ^ y) & 255], axis=-1).astype(np.uint8)


def main() -> None:
    import numpy as np

    name, width, height, pad = sys.argv[1], *map(int, sys.argv[2:5])
    crop = tuple(map(int, sys.argv[5].split(",")))
    stride = width * 4 + pad
    rgb = expected_rgb(width, height)
    image = np.full((height, stride), 0xEE, np.uint8)  # the padding is junk
    pixels = image[:, : width * 4].reshape(height, width, 4)
    pixels[:, :, 0], pixels[:, :, 1], pixels[:, :, 2] = rgb[:, :, 2], rgb[:, :, 1], rgb[:, :, 0]
    pixels[:, :, 3] = 0xFF
    frame = image.tobytes()

    pw = h._load_libpipewire()
    pw.pw_stream_trigger_process.argtypes, pw.pw_stream_trigger_process.restype = [
        ctypes.c_void_p], ctypes.c_int
    keep: list[object] = []
    stream = ctypes.c_void_p()

    def on_param(_data, param_id, pod_ptr):
        if param_id != pod.PARAM_FORMAT or not pod_ptr:
            return
        params = [
            pod.pod_object(pod.OBJ_PARAM_BUFFERS, pod.PARAM_BUFFERS, [
                (BUFFERS_BUFFERS, pod.pod_int(4)),
                (BUFFERS_BLOCKS, pod.pod_int(1)),
                (BUFFERS_SIZE, pod.pod_int(stride * height)),
                (BUFFERS_STRIDE, pod.pod_int(stride)),
                (pod.BUFFERS_DATATYPE, pod.pod_int(1 << pod.DATA_MEMFD)),
            ]),
            pod.meta_pod(pod.META_HEADER, pod.META_HEADER_SIZE),
            pod.meta_pod(pod.META_VIDEO_CROP, pod.META_VIDEO_CROP_SIZE),
        ]
        arr, bufs = h._pod_array(params)
        keep.extend([arr, bufs])
        pw.pw_stream_update_params(stream, arr, len(bufs))

    def on_state(_data, _old, new, error):  # for the test log
        print(f"pipewire_producer: state {h.STATE_NAMES.get(new, new)} {error or b''!r}",
              file=sys.stderr, flush=True)

    def on_process(_data):
        buf = pw.pw_stream_dequeue_buffer(stream)
        if not buf:
            return
        spa = buf.contents.buffer.contents
        d = spa.datas[0]
        if d.data and d.maxsize >= len(frame):
            ctypes.memmove(d.data, frame, len(frame))
            chunk = d.chunk.contents
            chunk.offset, chunk.size, chunk.stride, chunk.flags = 0, len(frame), stride, 0
        for i in range(spa.n_metas):
            meta = spa.metas[i]
            if meta.type == pod.META_VIDEO_CROP and meta.data:
                ctypes.memmove(meta.data, struct.pack("<iiII", *crop), 16)
            elif meta.type == pod.META_HEADER and meta.data:
                ctypes.memset(meta.data, 0, pod.META_HEADER_SIZE)
        pw.pw_stream_queue_buffer(stream, buf)

    pw.pw_init(None, None)
    loop = pw.pw_thread_loop_new(b"producer", None)
    context = pw.pw_context_new(pw.pw_thread_loop_get_loop(loop), None, 0)
    pw.pw_thread_loop_start(loop)
    pw.pw_thread_loop_lock(loop)
    core = pw.pw_context_connect(context, None, 0)
    props = pw.pw_properties_new_string(
        f"media.class=Video/Source node.name={name}".encode())
    stream.value = pw.pw_stream_new(core, name.encode(), props)
    events = h.PwStreamEvents(version=0, destroy=h.VOID_CB(), state_changed=h.STATE_CB(on_state),
                              param_changed=h.PARAM_CB(on_param), process=h.VOID_CB(on_process))
    hook = h.SpaHook()
    keep.extend([events, hook])
    pw.pw_stream_add_listener(stream, ctypes.byref(hook), ctypes.byref(events), None)
    fmt = pod.pod_object(pod.OBJ_FORMAT, pod.PARAM_ENUM_FORMAT, [
        (pod.FORMAT_MEDIA_TYPE, pod.pod_id(pod.MEDIA_TYPE_VIDEO)),
        (pod.FORMAT_MEDIA_SUBTYPE, pod.pod_id(pod.MEDIA_SUBTYPE_RAW)),
        (pod.FORMAT_VIDEO_FORMAT, pod.pod_id(pod.VIDEO_BGRX)),
        (pod.FORMAT_VIDEO_SIZE, pod.pod_rectangle(width, height)),
        (FORMAT_VIDEO_FRAMERATE, pod.pod(pod.T_FRACTION, struct.pack("<II", 10, 1))),
    ])
    arr, bufs = h._pod_array([fmt])
    keep.extend([arr, bufs])
    flags = FLAG_DRIVER | h.FLAG_MAP_BUFFERS
    res = pw.pw_stream_connect(stream, DIRECTION_OUTPUT, PW_ID_ANY, flags, arr, len(bufs))
    pw.pw_thread_loop_unlock(loop)
    if res < 0:
        sys.exit(f"pw_stream_connect failed: {res}")
    while True:  # killed by the test
        time.sleep(0.1)
        pw.pw_thread_loop_lock(loop)
        pw.pw_stream_trigger_process(stream)
        pw.pw_thread_loop_unlock(loop)


if __name__ == "__main__":
    main()
