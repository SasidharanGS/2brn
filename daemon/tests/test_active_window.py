"""Window lists and active-window detection on Windows (Win32 via ctypes) and Linux
(X11 via python-xlib; GNOME Wayland via 2brn's GNOME extension over D-Bus), and the
app exclusion that relies on them.

The OS calls are faked so these run on every CI platform; the platform-guarded
tests at the bottom exercise the real APIs where they exist.
"""

import ctypes
import json
import logging
import os
import struct
import sys
from dataclasses import dataclass
from types import SimpleNamespace

import pytest

from brn_daemon import capture
from brn_daemon.capture import (
    GNOME_EXTENSION,
    NO_WINDOW_LIST,
    WAYLAND,
    WAYLAND_CAPTURE,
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
FRAME_HOST_EXE = r"C:\Windows\System32\ApplicationFrameHost.exe"
STORE_APP_EXE = r"C:\Program Files\WindowsApps\Vault_1.0_x64\Vault.exe"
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
    cls: str = "Chrome_WidgetWin_1"  # window class
    children: tuple = ()  # child hwnds, in FakeUser32.children


class FakeUser32:
    """user32.dll over a dict of top-level windows, front to back."""

    def __init__(self):
        self.windows = {0x1234: FakeWindow()}
        self.children: dict[int, FakeWindow] = {}
        self.foreground = 0x1234
        self.enum_ok = True

    def EnumChildWindows(self, hwnd, callback, lparam):
        for child in self.windows[hwnd].children:
            if not callback(child, lparam):
                break
        return 1

    def GetClassNameW(self, hwnd, buf, size):
        buf.value = self.windows[hwnd].cls[: size - 1]
        return len(buf.value)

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
        pid_ref._obj.value = (self.windows.get(hwnd) or self.children[hwnd]).pid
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
        self.exe_paths = {4242: CHROME_EXE, 5151: KEEPASSXC_EXE, 6000: FRAME_HOST_EXE, 7000: STORE_APP_EXE}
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
            FRAME_HOST_EXE: "Application Frame Host", STORE_APP_EXE: "Vault",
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


def test_windows_store_app_is_named_after_its_own_process(windows):
    """A Store app's frame belongs to ApplicationFrameHost.exe; the app is the process
    of the frame's CoreWindow child."""
    user32 = windows["user32"]
    user32.windows[0x1234] = FakeWindow(title="Vault", pid=6000, cls="ApplicationFrameWindow",
                                        children=(0x1235, 0x1236))
    user32.children = {0x1235: FakeWindow(pid=6000), 0x1236: FakeWindow(pid=7000)}
    assert get_active_app() == ("Vault", "Vault")
    assert shows_private_window(windows_on_monitor(LEFT_MONITOR, get_windows_snapshot()), {"Vault"})


def test_windows_suspended_store_app_keeps_the_frame_host_name(windows):
    windows["user32"].windows[0x1234] = FakeWindow(title="Vault", pid=6000, cls="ApplicationFrameWindow")
    assert get_active_app() == ("Application Frame Host", "Vault")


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

class FakeXError(Exception):
    """Xlib.error.XError: the server refused a request, e.g. BadWindow."""


@dataclass
class FakeXWindow:
    wm_class: tuple | None = ("Navigator", "firefox")
    net_wm_name: str | bytes | None = 'Café "menu" — Mozilla Firefox'
    wm_name: str | None = "Cafe menu"
    state: tuple = ("_NET_WM_STATE_MAXIMIZED_VERT", "_NET_WM_STATE_MAXIMIZED_HORZ")
    map_state: int = 2  # IsViewable
    rect: tuple = (1920, 27, 4480, 1440)
    gone: bool = False  # closed after the stacking list was read


class FakeXDisplay:
    """An Xlib display over a dict of client windows, listed bottom first."""

    def __init__(self):
        self.atoms: dict[str, int] = {}
        self.windows = {
            0x1C00004: FakeXWindow(("keepassxc", "KeePassXC"), "Passwords.kdbx - KeePassXC", None, (), 2,
                                   (100, 100, 900, 700)),
            0x2200007: FakeXWindow(("Mail", "thunderbird"), "Inbox - Mozilla Thunderbird", None,
                                   ("_NET_WM_STATE_HIDDEN",), 2, (0, 0, 1920, 1080)),  # minimised, kept mapped
            0x2400001: FakeXWindow(("org.gnome.Nautilus", "Org.gnome.Nautilus"), "Home", None, (), 1,
                                   (0, 0, 1200, 800)),  # on another workspace: IsUnviewable
            0x3A00003: FakeXWindow(),
        }
        self.active: int | None = 0x3A00003
        self.has_wm = True
        self.closed = False
        self.root = FakeXRoot(self)

    def intern_atom(self, name):
        return self.atoms.setdefault(name, 100 + len(self.atoms))

    def screen(self):
        return SimpleNamespace(root=self.root)

    def create_resource_object(self, kind, window_id):
        assert kind == "window"
        return FakeXClient(self, window_id)

    def close(self):
        self.closed = True


def _prop(value):
    return SimpleNamespace(value=value)


class FakeXRoot:
    def __init__(self, display):
        self.display = display

    def get_full_property(self, atom, property_type):
        d = self.display
        if atom == d.intern_atom("_NET_CLIENT_LIST_STACKING"):
            return _prop(list(d.windows)) if d.has_wm else None
        if atom == d.intern_atom("_NET_ACTIVE_WINDOW"):
            return _prop([d.active or 0]) if d.has_wm else None
        return None

    def translate_coords(self, client, x, y):
        left, top, _, _ = client.window().rect
        return SimpleNamespace(x=left + x, y=top + y)


class FakeXClient:
    def __init__(self, display, window_id):
        self.display, self.id = display, window_id

    def window(self):
        win = self.display.windows.get(self.id)
        if win is None or win.gone:
            raise FakeXError("BadWindow")
        return win

    def get_geometry(self):
        left, top, right, bottom = self.window().rect
        return SimpleNamespace(width=right - left, height=bottom - top)

    def get_attributes(self):
        return SimpleNamespace(map_state=self.window().map_state)

    def get_wm_class(self):
        return self.window().wm_class

    def get_full_text_property(self, atom, property_type=0):
        win = self.window()
        if atom == self.display.intern_atom("_NET_WM_NAME"):
            return win.net_wm_name
        if atom == self.display.intern_atom("WM_NAME"):
            return win.wm_name
        return None

    def get_full_property(self, atom, property_type):
        win = self.window()
        if atom == self.display.intern_atom("_NET_WM_STATE") and win.state:
            return _prop([self.display.intern_atom(name) for name in win.state])
        return None


@pytest.fixture
def x11(monkeypatch):
    """Pretend to be on an X11 desktop; returns the fake display."""
    display = FakeXDisplay()
    monkeypatch.setattr(capture.platform, "system", lambda: "Linux")
    monkeypatch.setattr(capture, "_x11_conn", capture._X11(display, FakeXError))
    monkeypatch.setenv("DISPLAY", ":0")
    monkeypatch.setenv("XDG_SESSION_TYPE", "x11")
    monkeypatch.delenv("WAYLAND_DISPLAY", raising=False)
    return display


FIREFOX = WindowInfo("firefox", 'Café "menu" — Mozilla Firefox', (1920, 27, 4480, 1440), active=True)
KEEPASSXC = WindowInfo("KeePassXC", "Passwords.kdbx - KeePassXC", (100, 100, 900, 700))


def test_x11_snapshot_lists_showing_windows_front_to_back(x11):
    # Thunderbird is minimised (hidden) and Files is on another workspace (unviewable).
    assert get_windows_snapshot() == [FIREFOX, KEEPASSXC]


def test_x11_get_active_app(x11):
    assert get_active_app() == (FIREFOX.app_name, FIREFOX.title)


def test_x11_title_falls_back_to_wm_name(x11):
    x11.windows[0x3A00003] = FakeXWindow(("xterm", "XTerm"), None, "xterm")
    assert get_active_app() == ("XTerm", "xterm")


def test_x11_compound_text_title_is_decoded(x11):
    x11.windows[0x3A00003].net_wm_name = "Notes — Editor".encode()
    assert get_active_app()[1] == "Notes — Editor"


def test_x11_window_without_class_has_no_app_name(x11):
    x11.windows[0x3A00003] = FakeXWindow(None, "Untitled", None)
    assert get_active_app() == ("", "Untitled")


def test_x11_no_active_window(x11):
    x11.active = None
    assert get_active_app() == ("", "")
    assert [w.active for w in get_windows_snapshot()] == [False, False]


def test_x11_window_closed_mid_read_is_left_out(x11):
    x11.windows[0x1C00004].gone = True
    assert get_windows_snapshot() == [FIREFOX]
    assert not x11.closed  # a refused request leaves the connection in use


def test_x11_window_gone_gives_no_active_app(x11):
    x11.windows[0x3A00003].gone = True
    assert get_active_app() == ("", "")


def test_x11_private_firefox_window_is_private(x11):
    x11.windows[0x3A00003].net_wm_name = "Mozilla Firefox Private Browsing"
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
    x11.has_wm = False
    with pytest.raises(CaptureUnavailable) as exc:
        get_windows_snapshot()
    assert exc.value.reason == NO_WINDOW_LIST


def test_x11_with_no_windows_is_an_empty_list(x11):
    x11.windows, x11.active = {}, None
    assert get_windows_snapshot() == []


def test_x11_broken_connection_holds_capture_and_reconnects_next_time(x11, monkeypatch):
    def broken(*args):
        raise ConnectionResetError("X server went away")

    monkeypatch.setattr(x11.root, "get_full_property", broken)
    with pytest.raises(CaptureUnavailable) as exc:
        get_windows_snapshot()
    assert exc.value.reason == NO_WINDOW_LIST
    assert x11.closed and capture._x11_conn is None  # the next call opens a new connection


def test_x11_unreachable_display_holds_capture(x11, monkeypatch):
    def cannot_connect():
        raise ConnectionRefusedError("can't open display")

    monkeypatch.setattr(capture, "_x11_conn", None)
    monkeypatch.setattr(capture, "_x11", cannot_connect)
    with pytest.raises(CaptureUnavailable) as exc:
        get_windows_snapshot()
    assert exc.value.reason == NO_WINDOW_LIST


@pytest.mark.parametrize("env", [
    {"XDG_SESSION_TYPE": "wayland"},
    {"WAYLAND_DISPLAY": "wayland-0"},  # XWayland: DISPLAY is set too, but shows only X11 apps
])
def test_wayland_holds_capture(x11, monkeypatch, env):
    monkeypatch.setattr(capture, "_x11", lambda: pytest.fail("must not talk to X"))
    monkeypatch.setenv("XDG_CURRENT_DESKTOP", "LXQt")
    for name, value in env.items():
        monkeypatch.setenv(name, value)
    with pytest.raises(CaptureUnavailable) as exc:
        get_windows_snapshot()
    assert exc.value.reason == WAYLAND


# ── GNOME on Wayland: 2brn's GNOME extension ─────────────────────────────────

def _gnome_window(app, wm_class, title, x, y, width, height, *, monitor=0, focused=False):
    """One window as the extension's List method reports it (windows.js)."""
    return {
        "app": app, "wm_class": wm_class, "title": title, "x": x, "y": y,
        "width": width, "height": height, "monitor": monitor, "focused": focused,
    }


@pytest.fixture
def gnome(monkeypatch):
    """Pretend to be on GNOME Wayland; the extension's reply is ``gnome.windows`` (or
    ``gnome.error`` is raised). Records each D-Bus call in ``gnome.calls``."""
    state = SimpleNamespace(windows=[], error=None, calls=[])

    def dbus_call(bus_name, path, interface, method):
        state.calls.append((bus_name, path, interface, method))
        if state.error:
            raise state.error
        return (json.dumps(state.windows),)

    monkeypatch.setattr(capture.platform, "system", lambda: "Linux")
    monkeypatch.setattr(capture, "_dbus_call", dbus_call)
    monkeypatch.setattr(capture, "_x11", lambda: pytest.fail("must not talk to X"))
    monkeypatch.setenv("XDG_SESSION_TYPE", "wayland")
    monkeypatch.setenv("WAYLAND_DISPLAY", "wayland-0")
    monkeypatch.setenv("DISPLAY", ":0")  # XWayland
    monkeypatch.setenv("XDG_CURRENT_DESKTOP", "ubuntu:GNOME")
    return state


def test_gnome_snapshot_is_what_the_extension_reports(gnome):
    gnome.windows = [
        _gnome_window("KeePassXC", "org.keepassxc.KeePassXC", "Passwords.kdbx", 1920, 40, 600, 400,
                      monitor=1, focused=True),
        _gnome_window("Firefox", "firefox", "Docs — Mozilla Firefox", 0, 0, 1920, 1080),
    ]
    assert get_windows_snapshot() == [
        WindowInfo("KeePassXC", "Passwords.kdbx", (1920, 40, 2520, 440), active=True,
                   wm_class="org.keepassxc.KeePassXC"),
        WindowInfo("Firefox", "Docs — Mozilla Firefox", (0, 0, 1920, 1080), wm_class="firefox"),
    ]
    assert gnome.calls == [GNOME_LIST]


def test_gnome_without_the_extension_holds_capture_and_says_why_once(gnome, caplog):
    gnome.error = RuntimeError("[org.freedesktop.DBus.Error.UnknownObject] No such object path")
    with caplog.at_level(logging.WARNING, logger="brn_daemon.capture"):
        for _ in range(2):
            with pytest.raises(CaptureUnavailable) as exc:
                get_windows_snapshot()
            assert exc.value.reason == GNOME_EXTENSION
    assert len(caplog.records) == 1
    assert "Run setup again" in caplog.records[0].getMessage()


def test_gnome_garbled_reply_holds_capture(gnome, monkeypatch):
    monkeypatch.setattr(capture, "_dbus_call", lambda *args: ("not json",))
    with pytest.raises(CaptureUnavailable) as exc:
        get_windows_snapshot()
    assert exc.value.reason == NO_WINDOW_LIST


def test_gnome_excluded_app_matches_either_of_its_names(gnome, monkeypatch):
    """GNOME names a window's app after its .desktop file; its WM_CLASS (or Wayland app
    id) can differ. An exclusion naming either one drops the frame."""
    gnome.windows = [
        _gnome_window("Passwords and Keys", "org.gnome.seahorse.Application", "Login", 1800, 300, 400, 400),
        _gnome_window("Firefox", "firefox", "Docs", 0, 0, 1920, 1040, focused=True),
    ]
    on_left = windows_on_monitor(LEFT_MONITOR, get_windows_snapshot())
    assert ("Passwords and Keys", "Login") in on_left
    assert ("org.gnome.seahorse.Application", "Login") in on_left
    assert shows_private_window(on_left, {"Passwords and Keys"})
    assert shows_private_window(on_left, {"org.gnome.seahorse.application"})
    assert not shows_private_window(on_left, {"KeePassXC"})


@pytest.mark.parametrize("app,wm_class,title", [
    ("Firefox", "firefox", "Mozilla Firefox Private Browsing"),
    ("Google Chrome", "google-chrome", "New Incognito Tab - Google Chrome"),  # native Wayland Chrome
    ("Brave Web Browser", "brave-browser", "New Private Tab - Brave"),
])
def test_gnome_private_browser_windows_are_private(gnome, app, wm_class, title):
    gnome.windows = [_gnome_window(app, wm_class, title, 0, 0, 1920, 1040, focused=True)]
    assert shows_private_window(windows_on_monitor(LEFT_MONITOR, get_windows_snapshot()), set())


@pytest.mark.parametrize("app,wm_class", [
    # GNOME's name for the app (its .desktop Name) and the Wayland app id / X11 class.
    ("1Password", "1Password"),
    ("Bitwarden", "Bitwarden"),
    ("KeePassXC", "org.keepassxc.KeePassXC"),
    ("Keeper Password Manager", "keeper-password-manager"),
    ("Proton Pass", "proton-pass"),
    ("Mots de passe et clés", "org.gnome.seahorse.Application"),  # Seahorse, in French
])
def test_gnome_default_exclusions_cover_the_seeded_password_managers(gnome, app, wm_class):
    gnome.windows = [_gnome_window(app, wm_class, "Vault", 0, 0, 800, 600)]
    on_left = windows_on_monitor(LEFT_MONITOR, get_windows_snapshot())
    assert shows_private_window(on_left, DEFAULT_EXCLUDED_APPS_BY_OS["Linux"])


def test_gnome_is_told_apart_from_other_wayland_desktops(gnome, monkeypatch):
    monkeypatch.setenv("XDG_CURRENT_DESKTOP", "LXQt")
    with pytest.raises(CaptureUnavailable) as exc:
        get_windows_snapshot()
    assert exc.value.reason == WAYLAND
    assert gnome.calls == []


@pytest.mark.parametrize("env", [{"XDG_SESSION_TYPE": "wayland"}, {"WAYLAND_DISPLAY": "wayland-0"}])
def test_wayland_grabs_no_frames_until_portal_capture_lands(monkeypatch, env):
    """mss gets black frames on Wayland: the grab is held until #297 replaces it."""
    monkeypatch.delenv("XDG_SESSION_TYPE", raising=False)
    monkeypatch.delenv("WAYLAND_DISPLAY", raising=False)
    for name, value in env.items():
        monkeypatch.setenv(name, value)
    monkeypatch.setattr(capture, "_mss_instance", None)
    monkeypatch.setattr(capture.mss, "mss", lambda: pytest.fail("must not open mss"))
    for grab in (capture.capture_all_monitors_with_rects, capture.capture_all_monitors, capture.capture_screenshot):
        with pytest.raises(CaptureUnavailable) as exc:
            grab()
        assert exc.value.reason == WAYLAND_CAPTURE


GNOME_LIST = ("org.gnome.Shell", "/io/github/sasidharangs/TwoBrn", "io.github.sasidharangs.TwoBrn.Windows", "List")


class FakeBusConnection:
    """A jeepney blocking connection: ``answer(message)`` makes each reply, or raises."""

    def __init__(self, answer):
        self.answer, self.sent, self.closed = answer, [], False

    def send_and_get_reply(self, message, timeout=None):
        self.sent.append((message, timeout))
        return self.answer(message)

    def close(self):
        self.closed = True


@pytest.mark.skipif(not sys.platform.startswith("linux"), reason="jeepney is a Linux dependency")
def test_dbus_call_sends_the_method_call_and_keeps_the_connection(monkeypatch):
    from jeepney import HeaderFields, new_method_return
    from jeepney.io import blocking

    opened = []

    def open_connection(bus):
        opened.append((bus, FakeBusConnection(lambda message: new_method_return(message, "s", ("[]",)))))
        return opened[-1][1]

    monkeypatch.setattr(capture, "_session_bus", None)
    monkeypatch.setattr(blocking, "open_dbus_connection", open_connection)
    assert capture._dbus_call(*GNOME_LIST) == ("[]",)
    assert capture._dbus_call(*GNOME_LIST) == ("[]",)
    assert [bus for bus, _ in opened] == ["SESSION"]  # opened once, then reused
    message, timeout = opened[0][1].sent[0]
    fields = message.header.fields
    assert (
        fields[HeaderFields.destination], fields[HeaderFields.path],
        fields[HeaderFields.interface], fields[HeaderFields.member],
    ) == GNOME_LIST
    assert timeout == capture._DBUS_TIMEOUT_SECONDS


@pytest.mark.skipif(not sys.platform.startswith("linux"), reason="jeepney is a Linux dependency")
def test_dbus_call_error_reply_raises_and_a_broken_connection_is_dropped(monkeypatch):
    from jeepney import DBusErrorResponse, new_error

    def no_such_object(message):
        return new_error(message, "org.freedesktop.DBus.Error.UnknownObject", "s", ("No such object path",))

    conn = FakeBusConnection(no_such_object)
    monkeypatch.setattr(capture, "_session_bus", conn)
    with pytest.raises(DBusErrorResponse):
        capture._dbus_call(*GNOME_LIST)
    assert capture._session_bus is conn and not conn.closed  # an error reply leaves the connection fine

    def broken(message):
        raise ConnectionResetError("bus went away")

    conn.answer = broken
    with pytest.raises(ConnectionResetError):
        capture._dbus_call(*GNOME_LIST)
    assert capture._session_bus is None and conn.closed  # the next call opens a new one


def test_no_x11_display_holds_capture(x11, monkeypatch):
    monkeypatch.delenv("DISPLAY")
    with pytest.raises(CaptureUnavailable) as exc:
        get_windows_snapshot()
    assert exc.value.reason == NO_WINDOW_LIST


@pytest.mark.parametrize("display,session", [(":0", "wayland"), (None, "x11"), (None, None)])
def test_no_x11_display_gives_no_active_app_and_logs_once(x11, monkeypatch, caplog, display, session):
    monkeypatch.setattr(capture, "_x11", lambda: pytest.fail("must not talk to X"))
    for name, value in (("DISPLAY", display), ("XDG_SESSION_TYPE", session)):
        if value is None:
            monkeypatch.delenv(name, raising=False)
        else:
            monkeypatch.setenv(name, value)
    with caplog.at_level(logging.INFO, logger="brn_daemon.capture"):
        assert get_active_app() == ("", "")
        assert get_active_app() == ("", "")
    assert [r.levelno for r in caplog.records] == [logging.INFO]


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
def test_real_python_xlib_is_installed():
    from Xlib import display, error  # noqa: F401  (declared for Linux in pyproject.toml)


@pytest.mark.skipif(not sys.platform.startswith("linux"), reason="Linux")
def test_real_jeepney_is_installed():
    import jeepney.io.blocking  # noqa: F401  (declared for Linux in pyproject.toml)


@pytest.mark.skipif(not sys.platform.startswith("linux"), reason="Linux")
def test_real_linux_snapshot_without_display_holds_capture(monkeypatch):
    monkeypatch.delenv("DISPLAY", raising=False)
    monkeypatch.delenv("WAYLAND_DISPLAY", raising=False)
    monkeypatch.delenv("XDG_SESSION_TYPE", raising=False)
    with pytest.raises(CaptureUnavailable):
        get_windows_snapshot()
