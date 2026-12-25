"""Monitor names (capture.monitor_names): each OS's lookup, matched to mss's monitors.

The OS APIs are faked, so every path runs on every CI runner; the real lookups get a
smoke test on their own OS.
"""

import logging
import platform
import sys
from types import SimpleNamespace

import pytest

from brn_daemon import capture

# mss's monitors on the owner's Mac: the built-in display, and an LG above it to the left.
BUILT_IN = {"left": 0, "top": 0, "width": 1800, "height": 1169}
LG = {"left": -1029, "top": -1440, "width": 2560, "height": 1440}


@pytest.fixture(autouse=True)
def _fresh_lookup(monkeypatch):
    monkeypatch.setattr(capture, "_monitor_names_cache", None)
    monkeypatch.setattr(capture, "_logged_once", set())


def _edid(name: str) -> bytes:
    """A 128-byte EDID base block with the monitor name in its second descriptor."""
    text = (name.encode() + b"\n").ljust(13, b" ")
    descriptor = b"\0\0\0\xfc\0" + text
    return bytes(72) + descriptor + bytes(128 - 72 - 18)


def test_edid_model_reads_the_monitor_name_descriptor():
    assert capture._edid_model(_edid("LG ULTRAFINE")) == "LG ULTRAFINE"
    assert capture._edid_model(bytes(128)) is None  # no name descriptor
    assert capture._edid_model(b"") is None


# ── matching the OS's screens to mss's monitors ─────────────────────────────


def _with_screens(monkeypatch, screens):
    monkeypatch.setattr(capture, "_screens", lambda: screens)


def test_names_follow_mss_order_matched_by_rect(monkeypatch):
    _with_screens(
        monkeypatch,
        [
            capture._Screen("LG ULTRAFINE", -1029, -1440, 2560, 1440),
            capture._Screen("Built-in Retina Display", 0, 0, 1800, 1169),
        ],
    )
    assert capture.monitor_names([BUILT_IN, LG]) == ["Built-in Retina Display", "LG ULTRAFINE"]


def test_size_alone_matches_when_the_rects_disagree(monkeypatch):
    _with_screens(monkeypatch, [capture._Screen("LG ULTRAFINE", 0, 1169, 2560, 1440)])
    assert capture.monitor_names([LG]) == ["LG ULTRAFINE"]


def test_no_name_when_nothing_matches_or_the_size_is_ambiguous(monkeypatch):
    _with_screens(
        monkeypatch,
        [
            capture._Screen("DELL A", 5000, 0, 2560, 1440),
            capture._Screen("DELL B", 7560, 0, 2560, 1440),
        ],
    )
    assert capture.monitor_names([BUILT_IN, LG]) == [None, None]


def test_lookup_is_cached_until_the_layout_changes(monkeypatch):
    calls = []

    def screens():
        calls.append(1)
        return [capture._Screen("Built-in Retina Display", 0, 0, 1800, 1169)]

    monkeypatch.setattr(capture, "_screens", screens)
    capture.monitor_names([BUILT_IN, LG])
    capture.monitor_names([BUILT_IN, LG])
    assert len(calls) == 1
    capture.monitor_names([BUILT_IN])  # the LG was unplugged
    assert len(calls) == 2


def test_failed_lookup_gives_no_names_and_logs_once(monkeypatch, caplog):
    def broken():
        raise RuntimeError("no display server")

    monkeypatch.setattr(capture, "_screens", broken)
    with caplog.at_level(logging.WARNING, logger="brn_daemon.capture"):
        assert capture.monitor_names([BUILT_IN, LG]) == [None, None]
        assert capture.monitor_names([BUILT_IN]) == [None]  # new layout: tried again
    assert len([r for r in caplog.records if "monitor names" in r.message]) == 1


# ── macOS: NSScreen ─────────────────────────────────────────────────────────


def _ns_screen(name: str, x: float, y: float, width: float, height: float):
    frame = SimpleNamespace(
        origin=SimpleNamespace(x=x, y=y),
        size=SimpleNamespace(width=width, height=height),
    )
    return SimpleNamespace(localizedName=lambda: name, frame=lambda: frame)


def test_macos_names_flip_nsscreen_frames_to_top_left(monkeypatch):
    # NSScreen's frames, bottom-left origin: the LG sits above the built-in display.
    screens = [
        _ns_screen("Built-in Retina Display", 0, 0, 1800, 1169),
        _ns_screen("LG ULTRAFINE", -1029, 1169, 2560, 1440),
    ]
    monkeypatch.setattr(platform, "system", lambda: "Darwin")
    monkeypatch.setitem(
        sys.modules,
        "AppKit",
        SimpleNamespace(NSScreen=SimpleNamespace(screens=lambda: screens)),
    )
    assert capture.monitor_names([BUILT_IN, LG]) == ["Built-in Retina Display", "LG ULTRAFINE"]


# ── Windows: the EDID in the registry ───────────────────────────────────────


def test_windows_edid_is_read_from_the_monitors_registry_key(monkeypatch):
    opened = []

    class Key:
        def __enter__(self):
            return self

        def __exit__(self, *_):
            return False

    def open_key(root, path):
        opened.append((root, path))
        return Key()

    winreg = SimpleNamespace(
        HKEY_LOCAL_MACHINE="HKLM",
        OpenKey=open_key,
        QueryValueEx=lambda key, name: (_edid("DELL U2720Q"), 3),
    )
    monkeypatch.setitem(sys.modules, "winreg", winreg)

    device_id = r"\\?\DISPLAY#DELA0B5#5&2a1b3c4d&0&UID4353#{e6f07b5f-ee97-4a90-b076-33f57bf4eaa7}"
    assert capture._edid_model(capture._edid_windows(device_id)) == "DELL U2720Q"
    assert opened == [
        (
            "HKLM",
            r"SYSTEM\CurrentControlSet\Enum\DISPLAY\DELA0B5\5&2a1b3c4d&0&UID4353\Device Parameters",
        )
    ]


def test_windows_missing_edid_reads_as_empty(monkeypatch):
    def open_key(root, path):
        raise FileNotFoundError(path)

    monkeypatch.setitem(
        sys.modules,
        "winreg",
        SimpleNamespace(HKEY_LOCAL_MACHINE="HKLM", OpenKey=open_key),
    )
    assert capture._edid_windows(r"\\?\DISPLAY#DELA0B5#5&2a&0&UID1#{guid}") == b""
    assert capture._edid_windows("not a device path") == b""


# ── Linux: RandR on X11, nothing on Wayland ─────────────────────────────────


class FakeRandR:
    """An X display with two lit outputs (one with an EDID) and one unplugged."""

    def __init__(self):
        self.outputs = {
            61: SimpleNamespace(name="eDP-1", crtc=71, edid=[]),
            62: SimpleNamespace(name="DP-1", crtc=72, edid=list(_edid("LG ULTRAFINE"))),
            63: SimpleNamespace(name="HDMI-1", crtc=0, edid=[]),
        }
        self.crtcs = {
            71: SimpleNamespace(x=0, y=1440, width=1920, height=1080),
            72: SimpleNamespace(x=0, y=0, width=2560, height=1440),
        }
        resources = SimpleNamespace(outputs=list(self.outputs), config_timestamp=5)
        root = SimpleNamespace(xrandr_get_screen_resources_current=lambda: resources)
        self.screen = lambda: SimpleNamespace(root=root)

    def intern_atom(self, name):
        return 99

    def xrandr_get_output_info(self, output, timestamp):
        return self.outputs[output]

    def xrandr_get_crtc_info(self, crtc, timestamp):
        return self.crtcs[crtc]

    def xrandr_get_output_property(self, output, atom, prop_type, offset, length):
        return SimpleNamespace(value=self.outputs[output].edid)


def test_x11_names_prefer_the_edid_model_over_the_output_name(monkeypatch):
    monkeypatch.setattr(platform, "system", lambda: "Linux")
    monkeypatch.setenv("DISPLAY", ":0")
    monkeypatch.delenv("WAYLAND_DISPLAY", raising=False)
    monkeypatch.delenv("XDG_SESSION_TYPE", raising=False)
    monkeypatch.setattr(capture, "_x11_conn", capture._X11(FakeRandR(), Exception))

    laptop = {"left": 0, "top": 1440, "width": 1920, "height": 1080}
    lg = {"left": 0, "top": 0, "width": 2560, "height": 1440}
    assert capture.monitor_names([lg, laptop]) == ["LG ULTRAFINE", "eDP-1"]


def test_wayland_has_no_names(monkeypatch):
    monkeypatch.setattr(platform, "system", lambda: "Linux")
    monkeypatch.setenv("WAYLAND_DISPLAY", "wayland-0")
    monkeypatch.setattr(capture, "_x11", lambda: pytest.fail("must not talk to X"))
    assert capture.monitor_names([BUILT_IN]) == [None]


# ── the real lookups, on their own OS ───────────────────────────────────────


@pytest.mark.skipif(platform.system() not in ("Darwin", "Windows"), reason="macOS/Windows API")
def test_real_lookup_runs():
    """No assertion on the names: CI runners have virtual displays, or none."""
    screens = capture._screens()
    assert all(isinstance(s, capture._Screen) for s in screens)
