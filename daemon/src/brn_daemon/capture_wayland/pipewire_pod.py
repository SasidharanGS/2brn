"""SPA PODs for a PipeWire video stream, and frame conversion. Pure: no PipeWire needed.

PipeWire negotiates formats with SPA PODs. The C helpers that build them
(``spa_pod_builder_add_object``, ``SPA_POD_CHOICE_*``) are inline functions and
macros, not exported symbols, so the binary layout is built here by hand.
A POD is ``{uint32 size, uint32 type}`` + body, padded to 8 bytes; size excludes
the padding. Layout: https://docs.pipewire.org/page_spa_pod.html
"""

from __future__ import annotations

import struct
from dataclasses import dataclass

T_ID, T_INT, T_RECTANGLE, T_FRACTION, T_OBJECT, T_CHOICE = 3, 4, 10, 11, 15, 19
OBJ_FORMAT, OBJ_PARAM_BUFFERS, OBJ_PARAM_META = 0x40003, 0x40004, 0x40005
PARAM_ENUM_FORMAT, PARAM_FORMAT, PARAM_BUFFERS, PARAM_META = 3, 4, 5, 6
CHOICE_RANGE, CHOICE_ENUM, CHOICE_FLAGS = 1, 3, 4

FORMAT_MEDIA_TYPE, FORMAT_MEDIA_SUBTYPE = 1, 2
FORMAT_VIDEO_FORMAT, FORMAT_VIDEO_SIZE, FORMAT_VIDEO_MAX_FRAMERATE = 0x20001, 0x20003, 0x20005
MEDIA_TYPE_VIDEO, MEDIA_SUBTYPE_RAW = 2, 1

VIDEO_RGBX, VIDEO_BGRX, VIDEO_RGBA, VIDEO_BGRA = 7, 8, 11, 12
# Byte offsets of R, G, B within one 4-byte pixel, per accepted format.
CHANNELS = {
    VIDEO_RGBX: (0, 1, 2),
    VIDEO_RGBA: (0, 1, 2),
    VIDEO_BGRX: (2, 1, 0),
    VIDEO_BGRA: (2, 1, 0),
}

BUFFERS_DATATYPE = 6
META_TYPE, META_SIZE = 1, 2
META_HEADER, META_VIDEO_CROP = 1, 2
META_HEADER_SIZE, META_VIDEO_CROP_SIZE = 32, 16  # sizeof(spa_meta_header), sizeof(spa_meta_region)
DATA_MEMPTR, DATA_MEMFD = 1, 2


def pod(type_: int, body: bytes) -> bytes:
    return struct.pack("<II", len(body), type_) + body + b"\0" * (-len(body) % 8)


def pod_id(value: int) -> bytes:
    return pod(T_ID, struct.pack("<I", value))


def pod_int(value: int) -> bytes:
    return pod(T_INT, struct.pack("<i", value))


def pod_rectangle(width: int, height: int) -> bytes:
    return pod(T_RECTANGLE, struct.pack("<II", width, height))


def pod_choice(kind: int, child_type: int, fmt: str, *values: tuple[int, ...] | int) -> bytes:
    """A Choice POD. For Enum the first value is the default; Range is default, min, max."""
    packed = b"".join(
        struct.pack("<" + fmt, *(v if isinstance(v, tuple) else (v,))) for v in values
    )
    header = struct.pack("<IIII", kind, 0, struct.calcsize("<" + fmt), child_type)
    return pod(T_CHOICE, header + packed)


def pod_object(obj_type: int, param_id: int, props: list[tuple[int, bytes]]) -> bytes:
    body = struct.pack("<II", obj_type, param_id)
    body += b"".join(struct.pack("<II", key, 0) + value for key, value in props)
    return pod(T_OBJECT, body)


def enum_format_pod() -> bytes:
    """Raw video in a 4-byte RGB layout, any size, at most 1 frame per second."""
    return pod_object(
        OBJ_FORMAT,
        PARAM_ENUM_FORMAT,
        [
            (FORMAT_MEDIA_TYPE, pod_id(MEDIA_TYPE_VIDEO)),
            (FORMAT_MEDIA_SUBTYPE, pod_id(MEDIA_SUBTYPE_RAW)),
            (
                FORMAT_VIDEO_FORMAT,
                pod_choice(
                    CHOICE_ENUM,
                    T_ID,
                    "I",
                    VIDEO_BGRX,
                    VIDEO_BGRX,
                    VIDEO_RGBX,
                    VIDEO_BGRA,
                    VIDEO_RGBA,
                ),
            ),
            (
                FORMAT_VIDEO_SIZE,
                pod_choice(CHOICE_RANGE, T_RECTANGLE, "II", (1920, 1080), (1, 1), (16384, 16384)),
            ),
            # Lets a compositor throttle to 1 fps; it still sends the last change.
            (
                FORMAT_VIDEO_MAX_FRAMERATE,
                pod_choice(CHOICE_RANGE, T_FRACTION, "II", (1, 1), (0, 1), (1, 1)),
            ),
        ],
    )


def buffers_pod() -> bytes:
    """Shared-memory buffers only: we never ask for (or can read) DMA-BUF. A Flags choice,
    so it intersects with whatever set of data types the producer offers (a plain Int
    would have to match it exactly)."""
    return pod_object(
        OBJ_PARAM_BUFFERS,
        PARAM_BUFFERS,
        [
            (
                BUFFERS_DATATYPE,
                pod_choice(CHOICE_FLAGS, T_INT, "i", (1 << DATA_MEMFD) | (1 << DATA_MEMPTR)),
            ),
        ],
    )


def meta_pod(meta_type: int, size: int) -> bytes:
    return pod_object(
        OBJ_PARAM_META,
        PARAM_META,
        [
            (META_TYPE, pod_id(meta_type)),
            (META_SIZE, pod_int(size)),
        ],
    )


def stream_params_pods() -> list[bytes]:
    """What the reader asks for once a format is fixed: buffers plus header and crop meta."""
    return [
        buffers_pod(),
        meta_pod(META_HEADER, META_HEADER_SIZE),
        meta_pod(META_VIDEO_CROP, META_VIDEO_CROP_SIZE),
    ]


def parse_video_format(data: bytes) -> tuple[int, int, int] | None:
    """(spa video format, width, height) from a negotiated Format POD, or None."""
    if len(data) < 16:
        return None
    size, type_ = struct.unpack_from("<II", data)
    if type_ != T_OBJECT:
        return None
    values: dict[int, tuple[int, bytes]] = {}
    off, end = 16, min(8 + size, len(data))
    while off + 16 <= end:
        key, _flags, vsize, vtype = struct.unpack_from("<IIII", data, off)
        body = data[off + 16 : off + 16 + vsize]
        if vtype == T_CHOICE and len(body) >= 16:  # a fixed value can still come as a Choice
            _kind, _cflags, csize, vtype = struct.unpack_from("<IIII", body)
            body = body[16 : 16 + csize]
        values[key] = (vtype, body)
        off += 16 + vsize + (-vsize % 8)
    fmt, rect = values.get(FORMAT_VIDEO_FORMAT), values.get(FORMAT_VIDEO_SIZE)
    if not fmt or not rect or fmt[0] != T_ID or rect[0] != T_RECTANGLE:
        return None
    if len(fmt[1]) < 4 or len(rect[1]) < 8:
        return None
    (video_format,) = struct.unpack_from("<I", fmt[1])
    width, height = struct.unpack_from("<II", rect[1])
    return video_format, width, height


@dataclass
class RawFrame:
    """One frame as PipeWire delivered it: 4 bytes per pixel, rows ``stride`` bytes apart."""

    data: bytes
    video_format: int
    width: int
    height: int
    stride: int
    crop: tuple[int, int, int, int] | None = None  # x, y, width, height


def to_rgb(frame: RawFrame) -> tuple[int, int, bytes]:
    """Packed RGB from a 4-byte-per-pixel frame, honouring stride and the crop region.

    A crop that doesn't fit inside the frame is ignored (the whole frame is kept).
    """
    import numpy as np

    w, h = frame.width, frame.height
    stride = frame.stride or w * 4
    rows = np.frombuffer(frame.data, np.uint8, count=stride * h).reshape(h, stride)
    pixels = rows[:, : w * 4].reshape(h, w, 4)
    if frame.crop:
        x, y, cw, ch = frame.crop
        if cw and ch and x >= 0 and y >= 0 and x + cw <= w and y + ch <= h:
            pixels = pixels[y : y + ch, x : x + cw]
    rgb = pixels[:, :, list(CHANNELS[frame.video_format])]
    return rgb.shape[1], rgb.shape[0], np.ascontiguousarray(rgb).tobytes()
