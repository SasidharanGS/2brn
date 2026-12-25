"""PipeWire POD building/parsing and frame conversion (pure, every OS)."""

import struct

import pytest

from brn_daemon.capture_wayland import pipewire_pod as pod


def test_enum_format_pod_is_well_formed_and_parses_to_its_defaults():
    data = pod.enum_format_pod()
    size, type_ = struct.unpack_from("<II", data)
    assert type_ == pod.T_OBJECT
    assert len(data) == 8 + size + (-size % 8)
    assert len(data) % 8 == 0
    assert pod.parse_video_format(data) == (pod.VIDEO_BGRX, 1920, 1080)


def test_enum_format_offers_every_accepted_layout():
    data = pod.enum_format_pod()
    offered = {v for v in pod.CHANNELS if struct.pack("<I", v) in data}
    assert offered == set(pod.CHANNELS)


def test_parse_fixed_format():
    data = pod.pod_object(
        pod.OBJ_FORMAT,
        pod.PARAM_FORMAT,
        [
            (pod.FORMAT_MEDIA_TYPE, pod.pod_id(pod.MEDIA_TYPE_VIDEO)),
            (pod.FORMAT_VIDEO_FORMAT, pod.pod_id(pod.VIDEO_RGBA)),
            (pod.FORMAT_VIDEO_SIZE, pod.pod_rectangle(5120, 1440)),
        ],
    )
    assert pod.parse_video_format(data) == (pod.VIDEO_RGBA, 5120, 1440)


@pytest.mark.parametrize(
    "data",
    [
        b"",
        b"\0" * 8,
        pod.pod_int(3),
        pod.buffers_pod(),
        pod.pod_object(
            pod.OBJ_FORMAT,
            pod.PARAM_FORMAT,
            [  # size missing
                (pod.FORMAT_VIDEO_FORMAT, pod.pod_id(pod.VIDEO_BGRX)),
            ],
        ),
        pod.enum_format_pod()[:40],  # truncated
    ],
)
def test_parse_rejects_what_is_not_a_complete_video_format(data):
    assert pod.parse_video_format(data) is None


def test_stream_params_ask_for_shared_memory_and_header_and_crop_meta():
    buffers, header, crop = pod.stream_params_pods()
    # dataType is a Flags choice of MemFd | MemPtr, so it intersects with any producer set.
    assert (
        struct.pack("<IIII", pod.CHOICE_FLAGS, 0, 4, pod.T_INT)
        + struct.pack("<i", (1 << pod.DATA_MEMFD) | (1 << pod.DATA_MEMPTR))
        in buffers
    )
    assert struct.unpack_from("<II", header, 8) == (pod.OBJ_PARAM_META, pod.PARAM_META)
    assert struct.pack("<I", pod.META_VIDEO_CROP) in crop


def _frame(fmt, w, h, stride, pixel_at, crop=None):
    rows = []
    for y in range(h):
        row = b"".join(bytes(pixel_at(x, y)) for x in range(w))
        rows.append(row + b"\xee" * (stride - len(row)))  # padding must be ignored
    return pod.RawFrame(b"".join(rows), fmt, w, h, stride, crop)


@pytest.mark.parametrize(
    "fmt,order",
    [
        (pod.VIDEO_BGRX, "bgr"),
        (pod.VIDEO_BGRA, "bgr"),
        (pod.VIDEO_RGBX, "rgb"),
        (pod.VIDEO_RGBA, "rgb"),
    ],
)
def test_to_rgb_channel_order_and_padded_stride(fmt, order):
    def rgb(x, y):
        return (x * 10 % 256, y * 20 % 256, (x + y) % 256)

    def raw(x, y):
        r, g, b = rgb(x, y)
        return (b, g, r, 255) if order == "bgr" else (r, g, b, 255)

    w, h = 7, 5  # odd width, stride padded well beyond w * 4
    frame = _frame(fmt, w, h, w * 4 + 12, raw)
    expected = b"".join(bytes(rgb(x, y)) for y in range(h) for x in range(w))
    assert pod.to_rgb(frame) == (w, h, expected)


def test_to_rgb_applies_crop():
    frame = _frame(pod.VIDEO_RGBX, 6, 4, 32, lambda x, y: (x, y, 0, 0), crop=(1, 2, 3, 2))
    expected = bytes([1, 2, 0, 2, 2, 0, 3, 2, 0, 1, 3, 0, 2, 3, 0, 3, 3, 0])
    assert pod.to_rgb(frame) == (3, 2, expected)


@pytest.mark.parametrize("crop", [(1, 1, 5, 5), (-1, 0, 1, 1), (0, 0, 0, 0)])
def test_to_rgb_keeps_the_whole_frame_for_a_crop_that_does_not_fit(crop):
    frame = _frame(pod.VIDEO_RGBX, 2, 2, 8, lambda x, y: (1, 2, 3, 4), crop=crop)
    assert pod.to_rgb(frame) == (2, 2, bytes([1, 2, 3]) * 4)
