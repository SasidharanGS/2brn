"""Active-window detection on Windows (Win32 via ctypes) and Linux (X11 via xprop).

The OS calls are faked so these run on every CI platform; the platform-guarded
tests at the bottom exercise the real APIs where they exist.
"""

import ctypes
import logging
import os
import struct
import subprocess
import sys

import pytest

from brn_daemon import capture
from brn_daemon.capture import (
    ActiveWindow,
    get_active_app,
    get_app_for_monitor,
    get_windows_snapshot,
)
from brn_daemon.capture_policy import is_private_browser_window

LEFT_MONITOR = {"left": 0, "top": 0, "width": 1920, "height": 1080}
RIGHT_MONITOR = {"left": 1920, "top": 0, "width": 2560, "height": 1440}


@pytest.fixture(autouse=True)
def _fresh_state():
    capture._exe_app_name.cache_clear()
    capture._logged_once.clear()
    yield
    capture._exe_app_name.cache_clear()
    capture._logged_once.clear()


# ── Windows ──────────────────────────────────────────────────────────────────

class FakeUser32:
    def __init__(self, hwnd=0x1234, title="Example Domain - Google Chrome",
                 rect=(0, 0, 1920, 1040), pid=4242):
        self.hwnd, self.title, self.rect, self.pid = hwnd, title, rect, pid

    def GetForegroundWindow(self):
        return self.hwnd

    def GetWindowRect(self, hwnd, rect_ref):
        r = rect_ref._obj
        r.left, r.top, r.right, r.bottom = self.rect
        return 1

    def GetWindowTextLengthW(self, hwnd):
        return len(self.title)

    def GetWindowTextW(self, hwnd, buf, size):
        buf.value = self.title[: size - 1]
        return len(buf.value)

    def GetWindowThreadProcessId(self, hwnd, pid_ref):
        pid_ref._obj.value = self.pid
        return 1


class FakeKernel32:
    def __init__(self, exe_path=r"C:\Program Files\Google\Chrome\Application\chrome.exe",
                 can_open=True):
        self.exe_path, self.can_open = exe_path, can_open
        self.opened, self.closed = [], []

    def OpenProcess(self, access, inherit, pid):
        self.opened.append((access, pid))
        return 0x99 if self.can_open else None

    def QueryFullProcessImageNameW(self, handle, flags, buf, size_ref):
        buf.value = self.exe_path
        size_ref._obj.value = len(self.exe_path)
        return 1

    def CloseHandle(self, handle):
        self.closed.append(handle)
        return 1


class FakeVersion:
    """version.dll: one exe description, stored under US English / Unicode."""

    def __init__(self, description="Google Chrome"):
        self.description = description
        self._translation = ctypes.create_string_buffer(struct.pack("<HH", 0x0409, 0x04B0), 4)
        self._text = ctypes.create_unicode_buffer(description or "")

    def GetFileVersionInfoSizeW(self, path, handle):
        return 0 if self.description is None else 64

    def GetFileVersionInfoW(self, path, handle, size, data):
        return 1

    def VerQueryValueW(self, data, key, ptr_ref, len_ref):
        if key == r"\VarFileInfo\Translation":
            ptr_ref._obj.value = ctypes.addressof(self._translation)
            len_ref._obj.value = 4
            return 1
        if key == r"\StringFileInfo\040904b0\FileDescription":
            ptr_ref._obj.value = ctypes.addressof(self._text)
            len_ref._obj.value = len(self.description) + 1  # chars, including the NUL
            return 1
        return 0


@pytest.fixture
def windows(monkeypatch):
    """Pretend to be on Windows with fake DLLs; returns them for tweaking."""
    dlls = {"user32": FakeUser32(), "kernel32": FakeKernel32(), "version": FakeVersion()}
    monkeypatch.setattr(capture.platform, "system", lambda: "Windows")
    monkeypatch.setattr(capture, "_win32", lambda: (dlls["user32"], dlls["kernel32"], dlls["version"]))
    return dlls


def test_windows_snapshot_is_the_foreground_window(windows):
    assert get_windows_snapshot() == [
        ActiveWindow("Google Chrome", "Example Domain - Google Chrome", (0, 0, 1920, 1040)),
    ]
    assert windows["kernel32"].opened == [(0x1000, 4242)]  # PROCESS_QUERY_LIMITED_INFORMATION
    assert windows["kernel32"].closed == [0x99]


def test_windows_get_active_app(windows):
    assert get_active_app() == ("Google Chrome", "Example Domain - Google Chrome")


def test_windows_app_name_is_the_exe_stem_without_a_description(windows):
    windows["kernel32"].exe_path = r"C:\Users\me\AppData\Local\Programs\Tool\Tool.exe"
    windows["version"] = FakeVersion(description=None)
    assert get_active_app()[0] == "Tool"


def test_windows_unreadable_process_keeps_the_title(windows):
    windows["kernel32"].can_open = False
    assert get_active_app() == ("", "Example Domain - Google Chrome")
    assert windows["kernel32"].closed == []


def test_windows_no_foreground_window(windows):
    windows["user32"].hwnd = None
    assert get_windows_snapshot() == []
    assert get_active_app() == ("", "")


def test_windows_incognito_window_is_private(windows):
    windows["user32"].title = "New Incognito Tab - Google Chrome"
    assert is_private_browser_window(*get_active_app())


# ── Linux (X11) ──────────────────────────────────────────────────────────────

XPROP_ROOT = "_NET_ACTIVE_WINDOW(WINDOW): window id # 0x3a00003\n"
XPROP_WINDOW = (
    '_NET_WM_NAME(UTF8_STRING) = "Caf\\303\\251 \\"menu\\" \\\\ notes \u2014 Mozilla Firefox"\n'
    'WM_NAME(STRING) = "Cafe menu"\n'
    'WM_CLASS(STRING) = "Navigator", "firefox"\n'
)
XWININFO = """
xwininfo: Window id: 0x3a00003 "Cafe menu"

  Absolute upper-left X:  1920
  Absolute upper-left Y:  27
  Relative upper-left X:  0
  Relative upper-left Y:  0
  Width: 2560
  Height: 1413
  Depth: 24
"""


@pytest.fixture
def x11(monkeypatch):
    """Pretend to be on an X11 desktop; returns the faked tool outputs and the calls made."""
    outputs = {
        ("xprop", "-root", "_NET_ACTIVE_WINDOW"): XPROP_ROOT,
        ("xprop", "-id", "0x3a00003", "_NET_WM_NAME", "WM_NAME", "WM_CLASS"): XPROP_WINDOW,
        ("xwininfo", "-id", "0x3a00003"): XWININFO,
    }
    calls = []

    def run(*args):
        calls.append(args)
        result = outputs[args]
        if isinstance(result, Exception):
            raise result
        return result

    monkeypatch.setattr(capture.platform, "system", lambda: "Linux")
    monkeypatch.setattr(capture, "_run_x11_tool", run)
    monkeypatch.setenv("DISPLAY", ":0")
    monkeypatch.setenv("XDG_SESSION_TYPE", "x11")
    return outputs, calls


def test_x11_snapshot_is_the_active_window(x11):
    assert get_windows_snapshot() == [
        ActiveWindow("firefox", 'Café "menu" \\ notes \u2014 Mozilla Firefox', (1920, 27, 4480, 1440)),
    ]


def test_x11_title_falls_back_to_wm_name(x11):
    outputs, _ = x11
    outputs[("xprop", "-id", "0x3a00003", "_NET_WM_NAME", "WM_NAME", "WM_CLASS")] = (
        "_NET_WM_NAME:  not found.\n"
        'WM_NAME(STRING) = "xterm"\n'
        'WM_CLASS(STRING) = "xterm", "XTerm"\n'
    )
    assert get_active_app() == ("XTerm", "xterm")


def test_x11_window_without_class_has_no_app_name(x11):
    outputs, _ = x11
    outputs[("xprop", "-id", "0x3a00003", "_NET_WM_NAME", "WM_NAME", "WM_CLASS")] = (
        '_NET_WM_NAME(UTF8_STRING) = "Untitled"\nWM_NAME:  not found.\nWM_CLASS:  not found.\n'
    )
    assert get_active_app() == ("", "Untitled")


def test_x11_no_active_window(x11):
    outputs, calls = x11
    outputs[("xprop", "-root", "_NET_ACTIVE_WINDOW")] = "_NET_ACTIVE_WINDOW(WINDOW): window id # 0x0\n"
    assert get_windows_snapshot() == []
    assert len(calls) == 1


def test_x11_window_gone_mid_query_gives_no_info(x11):
    outputs, _ = x11
    outputs[("xwininfo", "-id", "0x3a00003")] = subprocess.CalledProcessError(1, "xwininfo")
    assert get_windows_snapshot() == []
    assert get_active_app() == ("", "")


def test_x11_private_firefox_window_is_private(x11):
    outputs, _ = x11
    outputs[("xprop", "-id", "0x3a00003", "_NET_WM_NAME", "WM_NAME", "WM_CLASS")] = (
        '_NET_WM_NAME(UTF8_STRING) = "Mozilla Firefox Private Browsing"\n'
        'WM_CLASS(STRING) = "Navigator", "firefox"\n'
    )
    assert is_private_browser_window(*get_active_app())


@pytest.mark.parametrize("display,session", [(":0", "wayland"), (None, "x11"), (None, None)])
def test_no_x11_display_gives_no_info_and_logs_once(x11, monkeypatch, caplog, display, session):
    _, calls = x11
    for name, value in (("DISPLAY", display), ("XDG_SESSION_TYPE", session)):
        if value is None:
            monkeypatch.delenv(name, raising=False)
        else:
            monkeypatch.setenv(name, value)
    with caplog.at_level(logging.INFO, logger="brn_daemon.capture"):
        assert get_windows_snapshot() == []
        assert get_active_app() == ("", "")
    assert calls == []
    assert [r.levelno for r in caplog.records] == [logging.INFO]


def test_missing_xprop_gives_no_info_and_logs_once(x11, caplog):
    outputs, _ = x11
    outputs[("xprop", "-root", "_NET_ACTIVE_WINDOW")] = FileNotFoundError(2, "No such file", "xprop")
    with caplog.at_level(logging.INFO, logger="brn_daemon.capture"):
        assert get_windows_snapshot() == []
        assert get_windows_snapshot() == []
    assert len(caplog.records) == 1
    assert "xprop or xwininfo not found" in caplog.records[0].getMessage()


def test_run_x11_tool_returns_stdout_and_raises_on_failure(monkeypatch):
    seen = {}

    def run(args, **kwargs):
        seen.update(kwargs, args=args)
        return subprocess.CompletedProcess(args, 0, stdout="out", stderr="")

    monkeypatch.setattr(capture.subprocess, "run", run)
    assert capture._run_x11_tool("xprop", "-root") == "out"
    assert seen["args"] == ("xprop", "-root")
    assert seen["check"] is True
    assert seen["timeout"] == 2


def test_parse_xwininfo_missing_fields():
    assert capture._parse_xwininfo("xwininfo: error: No such window") is None


# ── Monitor attribution (Windows and Linux) ──────────────────────────────────

@pytest.mark.parametrize("system", ["Windows", "Linux"])
def test_foreground_window_goes_to_the_monitor_holding_its_centre(monkeypatch, system):
    monkeypatch.setattr(capture.platform, "system", lambda: system)
    # Spills 200 px onto the left monitor, but its centre is on the right one.
    win = ActiveWindow("Code", "main.py - Visual Studio Code", (1720, 0, 4480, 1400))
    assert get_app_for_monitor(RIGHT_MONITOR, [win]) == ("Code", "main.py - Visual Studio Code")
    assert get_app_for_monitor(LEFT_MONITOR, [win]) == ("", "")


@pytest.mark.parametrize("system", ["Windows", "Linux"])
def test_no_foreground_window_gives_no_app_info(monkeypatch, system):
    monkeypatch.setattr(capture.platform, "system", lambda: system)
    monkeypatch.setattr(capture, "_active_window", lambda: pytest.fail("must not query the OS again"))
    assert get_app_for_monitor(LEFT_MONITOR, []) == ("", "")


# ── Real APIs, where the platform has them ───────────────────────────────────

@pytest.mark.skipif(sys.platform != "win32", reason="Win32 API")
def test_real_win32_signatures_and_snapshot():
    capture._win32.cache_clear()
    user32, kernel32, version = capture._win32()  # every function must exist
    snapshot = get_windows_snapshot()
    assert all(isinstance(w, ActiveWindow) for w in snapshot)
    assert len(snapshot) <= 1


@pytest.mark.skipif(sys.platform != "win32", reason="Win32 API")
def test_real_exe_description_is_read():
    kernel32_dll = os.path.join(os.environ["SystemRoot"], "System32", "kernel32.dll")
    name = capture._exe_app_name(kernel32_dll)
    assert name and name.lower() != "kernel32"  # the description, not the stem fallback


@pytest.mark.skipif(not sys.platform.startswith("linux"), reason="Linux")
def test_real_linux_snapshot_without_display(monkeypatch):
    monkeypatch.delenv("DISPLAY", raising=False)
    assert get_windows_snapshot() == []
