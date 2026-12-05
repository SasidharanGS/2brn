"""Window lists and active-window detection on Windows (Win32 via ctypes) and Linux
(X11 via xprop and xwininfo), and the app exclusion that relies on them.

The OS calls are faked so these run on every CI platform; the platform-guarded
tests at the bottom exercise the real APIs where they exist.
"""

import ctypes
import logging
import os
import struct
import subprocess
import sys
from dataclasses import dataclass
from types import SimpleNamespace

import pytest

from brn_daemon import capture
from brn_daemon.capture import (
    NO_WINDOW_LIST,
    WAYLAND,
    CaptureUnavailable,
    WindowInfo,
    get_active_app,
    get_app_for_monitor,
    get_windows_snapshot,
    windows_on_monitor,
)
from brn_daemon.capture_policy import is_private_browser_window, shows_private_window
from brn_daemon.db import DEFAULT_EXCLUDED_APPS_BY_OS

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

CHROME_EXE = r"C:\Program Files\Google\Chrome\Application\chrome.exe"
KEEPASSXC_EXE = r"C:\Program Files\KeePassXC\KeePassXC.exe"
E_INVALIDARG = -2147024809


@dataclass
class FakeWindow:
    title: str = "Example Domain - Google Chrome"
    rect: tuple = (-8, -8, 1928, 1048)  # GetWindowRect: counts the invisible resize border
    frame: tuple | None = (0, 0, 1920, 1040)  # DWM's visible frame; None: DWM can't say
    pid: int = 4242
    visible: bool = True
    iconic: bool = False
    cloaked: int = 0
    closed: bool = False  # closed after EnumWindows listed it


class FakeUser32:
    """user32.dll over a dict of top-level windows, front to back."""

    def __init__(self):
        self.windows = {0x1234: FakeWindow()}
        self.foreground = 0x1234
        self.enum_ok = True

    def EnumWindows(self, callback, lparam):
        for hwnd in list(self.windows):
            if not callback(hwnd, lparam):
                break
        return 1 if self.enum_ok else 0

    def IsWindowVisible(self, hwnd):
        return self.windows[hwnd].visible

    def IsIconic(self, hwnd):
        return self.windows[hwnd].iconic

    def GetForegroundWindow(self):
        return self.foreground

    def GetWindowRect(self, hwnd, rect_ref):
        if self.windows[hwnd].closed:
            return 0
        r = rect_ref._obj
        r.left, r.top, r.right, r.bottom = self.windows[hwnd].rect
        return 1

    def GetWindowTextLengthW(self, hwnd):
        return len(self.windows[hwnd].title)

    def GetWindowTextW(self, hwnd, buf, size):
        buf.value = self.windows[hwnd].title[: size - 1]
        return len(buf.value)

    def GetWindowThreadProcessId(self, hwnd, pid_ref):
        pid_ref._obj.value = self.windows[hwnd].pid
        return 1


class FakeDwmapi:
    def __init__(self, user32):
        self.user32 = user32

    def DwmGetWindowAttribute(self, hwnd, attribute, value_ref, size):
        win = self.user32.windows[hwnd]
        if attribute == 14:  # DWMWA_CLOAKED
            value_ref._obj.value = win.cloaked
            return 0
        if attribute == 9 and win.frame is not None and not win.closed:  # DWMWA_EXTENDED_FRAME_BOUNDS
            r = value_ref._obj
            r.left, r.top, r.right, r.bottom = win.frame
            return 0
        return E_INVALIDARG


class FakeKernel32:
    def __init__(self, can_open=True):
        self.exe_paths = {4242: CHROME_EXE, 5151: KEEPASSXC_EXE}
        self.can_open = can_open
        self.opened, self.closed = [], []

    def OpenProcess(self, access, inherit, pid):
        self.opened.append((access, pid))
        return pid if self.can_open else None  # the handle is the pid, to tell them apart

    def QueryFullProcessImageNameW(self, handle, flags, buf, size_ref):
        buf.value = self.exe_paths[handle]
        size_ref._obj.value = len(buf.value)
        return 1

    def CloseHandle(self, handle):
        self.closed.append(handle)
        return 1


class FakeVersion:
    """version.dll: each exe's description, stored under US English / Unicode."""

    def __init__(self, descriptions=None):
        self.descriptions = descriptions if descriptions is not None else {
            CHROME_EXE: "Google Chrome", KEEPASSXC_EXE: "KeePassXC",
        }
        self._translation = ctypes.create_string_buffer(struct.pack("<HH", 0x0409, 0x04B0), 4)
        self._texts: dict[str, ctypes.Array] = {}

    def GetFileVersionInfoSizeW(self, path, handle):
        return 64 if self.descriptions.get(path) else 0

    def GetFileVersionInfoW(self, path, handle, size, data):
        data.value = path.encode()  # remember which exe this block is for
        return 1

    def VerQueryValueW(self, data, key, ptr_ref, len_ref):
        if key == r"\VarFileInfo\Translation":
            ptr_ref._obj.value = ctypes.addressof(self._translation)
            len_ref._obj.value = 4
            return 1
        if key == r"\StringFileInfo\040904b0\FileDescription":
            description = self.descriptions[data.value.decode()]
            text = self._texts.setdefault(description, ctypes.create_unicode_buffer(description))
            ptr_ref._obj.value = ctypes.addressof(text)
            len_ref._obj.value = len(description) + 1  # chars, including the NUL
            return 1
        return 0


@pytest.fixture
def windows(monkeypatch):
    """Pretend to be on Windows with fake DLLs; returns them for tweaking."""
    user32 = FakeUser32()
    dlls = {"user32": user32, "kernel32": FakeKernel32(), "version": FakeVersion(),
            "dwmapi": FakeDwmapi(user32)}
    monkeypatch.setattr(capture.platform, "system", lambda: "Windows")
    monkeypatch.setattr(capture, "_win32", lambda: SimpleNamespace(**dlls, WNDENUMPROC=lambda f: f))
    return dlls


def test_windows_snapshot_lists_every_showing_window_front_to_back(windows):
    user32 = windows["user32"]
    user32.windows = {
        0x1234: FakeWindow(),
        0x2000: FakeWindow(title="Passwords.kdbx - KeePassXC", pid=5151, frame=(600, 200, 1400, 800)),
        0x3000: FakeWindow(title="Hidden helper", visible=False),
        0x4000: FakeWindow(title="Minimised", iconic=True),
        0x5000: FakeWindow(title="On another desktop", cloaked=2),  # DWM_CLOAKED_SHELL
    }
    assert get_windows_snapshot() == [
        WindowInfo("Google Chrome", "Example Domain - Google Chrome", (0, 0, 1920, 1040), active=True),
        WindowInfo("KeePassXC", "Passwords.kdbx - KeePassXC", (600, 200, 1400, 800)),
    ]
    assert windows["kernel32"].opened == [(0x1000, 4242), (0x1000, 5151)]  # PROCESS_QUERY_LIMITED_INFORMATION
    assert windows["kernel32"].closed == [4242, 5151]


def test_windows_bounds_fall_back_to_the_window_rect_when_dwm_cant_say(windows):
    windows["user32"].windows[0x1234].frame = None
    assert get_windows_snapshot()[0].rect == (-8, -8, 1928, 1048)


def test_windows_window_closed_mid_walk_is_left_out(windows):
    windows["user32"].windows[0x1234].closed = True
    assert get_windows_snapshot() == []


def test_windows_unreadable_window_list_holds_capture(windows):
    windows["user32"].enum_ok = False
    with pytest.raises(CaptureUnavailable) as exc:
        get_windows_snapshot()
    assert exc.value.reason == NO_WINDOW_LIST


def test_windows_os_error_holds_capture(windows, monkeypatch):
    def no_user32():
        raise OSError("no user32")

    monkeypatch.setattr(capture, "_win32", no_user32)
    with pytest.raises(CaptureUnavailable) as exc:
        get_windows_snapshot()
    assert exc.value.reason == NO_WINDOW_LIST


def test_windows_get_active_app(windows):
    assert get_active_app() == ("Google Chrome", "Example Domain - Google Chrome")


def test_windows_app_name_is_the_exe_stem_without_a_description(windows):
    windows["kernel32"].exe_paths[4242] = r"C:\Users\me\AppData\Local\Programs\Tool\Tool.exe"
    assert get_active_app()[0] == "Tool"


def test_windows_unreadable_process_keeps_the_title(windows):
    windows["kernel32"].can_open = False
    assert get_active_app() == ("", "Example Domain - Google Chrome")
    assert windows["kernel32"].closed == []


def test_windows_no_foreground_window(windows):
    windows["user32"].foreground = None
    assert get_active_app() == ("", "")
    assert [w.active for w in get_windows_snapshot()] == [False]


def test_windows_incognito_window_is_private(windows):
    windows["user32"].windows[0x1234].title = "New Incognito Tab - Google Chrome"
    assert is_private_browser_window(*get_active_app())


def test_windows_excluded_app_behind_another_window_drops_the_frame(windows, monkeypatch):
    """A password manager in a corner of the screen, behind the foreground browser,
    still keeps the frame from being saved, with the names Windows reports."""
    windows["user32"].windows[0x2000] = FakeWindow(
        title="Passwords.kdbx - KeePassXC", pid=5151, frame=(1500, 700, 1900, 1000),
    )
    snapshot = get_windows_snapshot()
    excluded = set(DEFAULT_EXCLUDED_APPS_BY_OS["Windows"])
    on_left = windows_on_monitor(LEFT_MONITOR, snapshot)
    assert ("KeePassXC", "Passwords.kdbx - KeePassXC") in on_left
    assert shows_private_window([get_app_for_monitor(LEFT_MONITOR, snapshot), *on_left], excluded)
    # A maximised window's frame stays on its own monitor.
    assert not shows_private_window(windows_on_monitor(RIGHT_MONITOR, snapshot), excluded)


# ── Linux (X11) ──────────────────────────────────────────────────────────────

XPROP_ACTIVE = "_NET_ACTIVE_WINDOW(WINDOW): window id # 0x3a00003\n"
XPROP_ROOT = XPROP_ACTIVE + (
    # Bottom first: KeePassXC, minimised Thunderbird, Files on another workspace, Firefox on top.
    "_NET_CLIENT_LIST_STACKING(WINDOW): window id # 0x1c00004, 0x2200007, 0x2400001, 0x3a00003\n"
)
XPROP_WINDOW = (
    '_NET_WM_NAME(UTF8_STRING) = "Caf\\303\\251 \\"menu\\" \\\\ notes — Mozilla Firefox"\n'
    'WM_NAME(STRING) = "Cafe menu"\n'
    'WM_CLASS(STRING) = "Navigator", "firefox"\n'
    "_NET_WM_STATE(ATOM) = _NET_WM_STATE_MAXIMIZED_VERT, _NET_WM_STATE_MAXIMIZED_HORZ\n"
)


def _xwininfo(x, y, width, height, map_state="IsViewable"):
    return f"""
xwininfo: Window id: 0x0 "window"

  Absolute upper-left X:  {x}
  Absolute upper-left Y:  {y}
  Relative upper-left X:  0
  Relative upper-left Y:  0
  Width: {width}
  Height: {height}
  Depth: 24
  Map State: {map_state}
"""


def _props(window_id):
    return ("xprop", "-id", window_id, "_NET_WM_NAME", "WM_NAME", "WM_CLASS", "_NET_WM_STATE")


@pytest.fixture
def x11(monkeypatch):
    """Pretend to be on an X11 desktop; returns the faked tool outputs and the calls made."""
    outputs = {
        ("xprop", "-root", "_NET_ACTIVE_WINDOW"): XPROP_ACTIVE,
        ("xprop", "-root", "_NET_ACTIVE_WINDOW", "_NET_CLIENT_LIST_STACKING"): XPROP_ROOT,
        _props("0x3a00003"): XPROP_WINDOW,
        ("xwininfo", "-id", "0x3a00003"): _xwininfo(1920, 27, 2560, 1413),
        _props("0x1c00004"): (
            '_NET_WM_NAME(UTF8_STRING) = "Passwords.kdbx - KeePassXC"\n'
            'WM_CLASS(STRING) = "keepassxc", "KeePassXC"\n'
            "_NET_WM_STATE:  not found.\n"
        ),
        ("xwininfo", "-id", "0x1c00004"): _xwininfo(100, 100, 800, 600),
        _props("0x2200007"): (
            '_NET_WM_NAME(UTF8_STRING) = "Inbox - Mozilla Thunderbird"\n'
            'WM_CLASS(STRING) = "Mail", "thunderbird"\n'
            "_NET_WM_STATE(ATOM) = _NET_WM_STATE_HIDDEN\n"
        ),
        ("xwininfo", "-id", "0x2200007"): _xwininfo(0, 0, 1920, 1080),  # mapped, for thumbnails
        _props("0x2400001"): (
            '_NET_WM_NAME(UTF8_STRING) = "Home"\n'
            'WM_CLASS(STRING) = "org.gnome.Nautilus", "Org.gnome.Nautilus"\n'
        ),
        ("xwininfo", "-id", "0x2400001"): _xwininfo(0, 0, 1200, 800, map_state="IsUnviewable"),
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
    monkeypatch.delenv("WAYLAND_DISPLAY", raising=False)
    return outputs, calls


FIREFOX = WindowInfo("firefox", 'Café "menu" \\ notes — Mozilla Firefox', (1920, 27, 4480, 1440), active=True)
KEEPASSXC = WindowInfo("KeePassXC", "Passwords.kdbx - KeePassXC", (100, 100, 900, 700))


def test_x11_snapshot_lists_showing_windows_front_to_back(x11):
    # Thunderbird is minimised (hidden) and Files is on another workspace (unviewable).
    assert get_windows_snapshot() == [FIREFOX, KEEPASSXC]


def test_x11_get_active_app(x11):
    assert get_active_app() == (FIREFOX.app_name, FIREFOX.title)


def test_x11_title_falls_back_to_wm_name(x11):
    outputs, _ = x11
    outputs[_props("0x3a00003")] = (
        "_NET_WM_NAME:  not found.\n"
        'WM_NAME(STRING) = "xterm"\n'
        'WM_CLASS(STRING) = "xterm", "XTerm"\n'
    )
    assert get_active_app() == ("XTerm", "xterm")


def test_x11_window_without_class_has_no_app_name(x11):
    outputs, _ = x11
    outputs[_props("0x3a00003")] = (
        '_NET_WM_NAME(UTF8_STRING) = "Untitled"\nWM_NAME:  not found.\nWM_CLASS:  not found.\n'
    )
    assert get_active_app() == ("", "Untitled")


def test_x11_no_active_window(x11):
    outputs, calls = x11
    outputs[("xprop", "-root", "_NET_ACTIVE_WINDOW")] = "_NET_ACTIVE_WINDOW(WINDOW): window id # 0x0\n"
    assert get_active_app() == ("", "")
    assert len(calls) == 1


def test_x11_window_closed_mid_query_is_left_out(x11):
    outputs, _ = x11
    outputs[("xwininfo", "-id", "0x1c00004")] = subprocess.CalledProcessError(1, "xwininfo")
    assert get_windows_snapshot() == [FIREFOX]


def test_x11_window_gone_mid_query_gives_no_active_app(x11):
    outputs, _ = x11
    outputs[("xwininfo", "-id", "0x3a00003")] = subprocess.CalledProcessError(1, "xwininfo")
    assert get_active_app() == ("", "")


def test_x11_private_firefox_window_is_private(x11):
    outputs, _ = x11
    outputs[_props("0x3a00003")] = (
        '_NET_WM_NAME(UTF8_STRING) = "Mozilla Firefox Private Browsing"\n'
        'WM_CLASS(STRING) = "Navigator", "firefox"\n'
    )
    assert is_private_browser_window(*get_active_app())


def test_x11_excluded_app_behind_another_window_drops_the_frame(x11):
    """KeePassXC behind Firefox on the left monitor keeps that frame from being saved,
    with the names X11 reports; the right monitor, showing only Firefox, is kept."""
    snapshot = get_windows_snapshot()
    excluded = set(DEFAULT_EXCLUDED_APPS_BY_OS["Linux"])
    left = [get_app_for_monitor(LEFT_MONITOR, snapshot), *windows_on_monitor(LEFT_MONITOR, snapshot)]
    right = [get_app_for_monitor(RIGHT_MONITOR, snapshot), *windows_on_monitor(RIGHT_MONITOR, snapshot)]
    assert shows_private_window(left, excluded)
    assert not shows_private_window(right, excluded)


def test_x11_without_a_window_manager_holds_capture(x11):
    outputs, _ = x11
    outputs[("xprop", "-root", "_NET_ACTIVE_WINDOW", "_NET_CLIENT_LIST_STACKING")] = (
        "_NET_ACTIVE_WINDOW:  not found.\n_NET_CLIENT_LIST_STACKING:  not found.\n"
    )
    with pytest.raises(CaptureUnavailable) as exc:
        get_windows_snapshot()
    assert exc.value.reason == NO_WINDOW_LIST


def test_x11_with_no_windows_is_an_empty_list(x11):
    outputs, _ = x11
    outputs[("xprop", "-root", "_NET_ACTIVE_WINDOW", "_NET_CLIENT_LIST_STACKING")] = (
        "_NET_ACTIVE_WINDOW(WINDOW): window id # 0x0\n_NET_CLIENT_LIST_STACKING(WINDOW): window id # \n"
    )
    assert get_windows_snapshot() == []


@pytest.mark.parametrize("env", [
    {"XDG_SESSION_TYPE": "wayland"},
    {"WAYLAND_DISPLAY": "wayland-0"},  # XWayland: DISPLAY is set too, but shows only X11 apps
])
def test_wayland_holds_capture(x11, monkeypatch, env):
    _, calls = x11
    for name, value in env.items():
        monkeypatch.setenv(name, value)
    with pytest.raises(CaptureUnavailable) as exc:
        get_windows_snapshot()
    assert exc.value.reason == WAYLAND
    assert calls == []


def test_no_x11_display_holds_capture(x11, monkeypatch):
    monkeypatch.delenv("DISPLAY")
    with pytest.raises(CaptureUnavailable) as exc:
        get_windows_snapshot()
    assert exc.value.reason == NO_WINDOW_LIST


@pytest.mark.parametrize("display,session", [(":0", "wayland"), (None, "x11"), (None, None)])
def test_no_x11_display_gives_no_active_app_and_logs_once(x11, monkeypatch, caplog, display, session):
    _, calls = x11
    for name, value in (("DISPLAY", display), ("XDG_SESSION_TYPE", session)):
        if value is None:
            monkeypatch.delenv(name, raising=False)
        else:
            monkeypatch.setenv(name, value)
    with caplog.at_level(logging.INFO, logger="brn_daemon.capture"):
        assert get_active_app() == ("", "")
        assert get_active_app() == ("", "")
    assert calls == []
    assert [r.levelno for r in caplog.records] == [logging.INFO]


def test_missing_xprop_holds_capture_and_logs_once(x11, caplog):
    outputs, _ = x11
    outputs[("xprop", "-root", "_NET_ACTIVE_WINDOW", "_NET_CLIENT_LIST_STACKING")] = (
        FileNotFoundError(2, "No such file", "xprop")
    )
    with caplog.at_level(logging.INFO, logger="brn_daemon.capture"):
        for _ in range(2):
            with pytest.raises(CaptureUnavailable) as exc:
                get_windows_snapshot()
            assert exc.value.reason == NO_WINDOW_LIST
    assert len(caplog.records) == 1
    assert "xprop" in caplog.records[0].getMessage()


def test_missing_xprop_gives_no_active_app_and_logs_once(x11, caplog):
    outputs, _ = x11
    outputs[("xprop", "-root", "_NET_ACTIVE_WINDOW")] = FileNotFoundError(2, "No such file", "xprop")
    with caplog.at_level(logging.INFO, logger="brn_daemon.capture"):
        assert get_active_app() == ("", "")
        assert get_active_app() == ("", "")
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


# ── Monitor attribution and window lists (Windows and Linux) ─────────────────

@pytest.mark.parametrize("system", ["Windows", "Linux"])
def test_foreground_window_goes_to_the_monitor_holding_its_centre(monkeypatch, system):
    monkeypatch.setattr(capture.platform, "system", lambda: system)
    # Spills 200 px onto the left monitor, but its centre is on the right one.
    win = WindowInfo("Code", "main.py - Visual Studio Code", (1720, 0, 4480, 1400), active=True)
    assert get_app_for_monitor(RIGHT_MONITOR, [win]) == ("Code", "main.py - Visual Studio Code")
    assert get_app_for_monitor(LEFT_MONITOR, [win]) == ("", "")


@pytest.mark.parametrize("system", ["Windows", "Linux"])
def test_only_the_foreground_window_labels_a_frame(monkeypatch, system):
    monkeypatch.setattr(capture.platform, "system", lambda: system)
    taskbar = WindowInfo("Windows Explorer", "", (0, 1040, 1920, 1080))
    editor = WindowInfo("Code", "main.py", (0, 0, 1920, 1040), active=True)
    assert get_app_for_monitor(LEFT_MONITOR, [taskbar, editor]) == ("Code", "main.py")
    assert get_app_for_monitor(LEFT_MONITOR, [taskbar]) == ("", "")


@pytest.mark.parametrize("system", ["Windows", "Linux"])
def test_no_windows_gives_no_app_info(monkeypatch, system):
    monkeypatch.setattr(capture.platform, "system", lambda: system)
    monkeypatch.setattr(capture, "_active_window", lambda: pytest.fail("must not query the OS again"))
    assert get_app_for_monitor(LEFT_MONITOR, []) == ("", "")


@pytest.mark.parametrize("system", ["Windows", "Linux"])
def test_windows_on_monitor_lists_every_window_overlapping_it(monkeypatch, system):
    monkeypatch.setattr(capture.platform, "system", lambda: system)
    editor = WindowInfo("Code", "main.py", (0, 0, 1920, 1040), active=True)
    vault = WindowInfo("1Password", "Vault", (1800, 300, 2200, 700))  # straddles both monitors
    sliver = WindowInfo("Helper", "", (10, 10, 15, 400))  # under 10 px wide
    elsewhere = WindowInfo("Mail", "Inbox", (2000, 0, 2800, 600))
    snapshot = [editor, vault, sliver, elsewhere]
    assert windows_on_monitor(LEFT_MONITOR, snapshot) == [("Code", "main.py"), ("1Password", "Vault")]
    assert windows_on_monitor(RIGHT_MONITOR, snapshot) == [("1Password", "Vault"), ("Mail", "Inbox")]


def test_other_systems_hold_capture(monkeypatch):
    monkeypatch.setattr(capture.platform, "system", lambda: "FreeBSD")
    with pytest.raises(CaptureUnavailable):
        get_windows_snapshot()


def test_macos_quartz_failure_holds_capture(monkeypatch):
    monkeypatch.setattr(capture.platform, "system", lambda: "Darwin")
    monkeypatch.setitem(sys.modules, "Quartz", None)  # import fails
    with pytest.raises(CaptureUnavailable) as exc:
        get_windows_snapshot()
    assert exc.value.reason == NO_WINDOW_LIST


# ── Real APIs, where the platform has them ───────────────────────────────────

@pytest.mark.skipif(sys.platform != "win32", reason="Win32 API")
def test_real_win32_signatures_and_snapshot():
    capture._win32.cache_clear()
    capture._win32()  # every function must exist
    snapshot = get_windows_snapshot()
    assert all(isinstance(w, WindowInfo) for w in snapshot)
    assert sum(w.active for w in snapshot) <= 1
    assert all(w.rect[0] <= w.rect[2] and w.rect[1] <= w.rect[3] for w in snapshot)


@pytest.mark.skipif(sys.platform != "win32", reason="Win32 API")
def test_real_exe_description_is_read():
    kernel32_dll = os.path.join(os.environ["SystemRoot"], "System32", "kernel32.dll")
    name = capture._exe_app_name(kernel32_dll)
    assert name and name.lower() != "kernel32"  # the description, not the stem fallback


@pytest.mark.skipif(not sys.platform.startswith("linux"), reason="Linux")
def test_real_linux_snapshot_without_display_holds_capture(monkeypatch):
    monkeypatch.delenv("DISPLAY", raising=False)
    monkeypatch.delenv("WAYLAND_DISPLAY", raising=False)
    monkeypatch.delenv("XDG_SESSION_TYPE", raising=False)
    with pytest.raises(CaptureUnavailable):
        get_windows_snapshot()
