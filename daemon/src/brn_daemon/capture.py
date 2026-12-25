import functools
import io
import json
import logging
import os
import platform
import secrets
import socket
import struct
import tempfile
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path, PureWindowsPath
from typing import Any, NamedTuple

import mss
import mss.exception
from PIL import Image

from brn_daemon.db import get_brn_home

logger = logging.getLogger(__name__)


def get_active_app() -> tuple[str, str]:
    """Return (app_name, window_title) for the currently focused window."""
    system = platform.system()
    try:
        if system == "Darwin":
            try:
                from AppKit import NSWorkspace  # type: ignore

                ws = NSWorkspace.sharedWorkspace()
                app = ws.frontmostApplication()
                app_name = app.localizedName() or ""
            except Exception:
                app_name = ""
            try:
                import Quartz  # type: ignore[import-untyped]

                wins = Quartz.CGWindowListCopyWindowInfo(  # type: ignore[attr-defined]
                    Quartz.kCGWindowListOptionOnScreenOnly  # type: ignore[attr-defined]
                    | Quartz.kCGWindowListExcludeDesktopElements,  # type: ignore[attr-defined]
                    Quartz.kCGNullWindowID,  # type: ignore[attr-defined]
                )
                for w in wins:
                    if w.get("kCGWindowOwnerName") == app_name and w.get("kCGWindowName"):
                        return app_name, w["kCGWindowName"]
            except Exception:
                pass
            return app_name, ""
        win = _active_window()
        return (win.app_name, win.title) if win else ("", "")
    except Exception as exc:
        logger.debug("Could not get active app: %s", exc)
        return "", ""


# ── Windows and Linux: every window that can be showing ──────────────────────
#
# Off macOS the per-tick snapshot is a list of WindowInfo, front to back: every
# top-level window that isn't hidden or minimised. App exclusion checks all of
# them (windows_on_monitor). Each frame is labelled with the foreground window,
# on the monitor that contains its centre; the other monitors get no label.
#
# Capture is held back (CaptureUnavailable) wherever that list can't be read:
# a screenshot that may show an excluded app must not be saved.
#
# On Wayland the list comes from the desktop itself: on GNOME, from 2brn's GNOME
# Shell extension (ui/gnome-extension) over D-Bus; on KDE Plasma, from a KWin script
# loaded over D-Bus; on Sway and Hyprland, from their IPC sockets.

WAYLAND = "wayland"  # a Wayland desktop whose window list 2brn can't read (not one of those)
GNOME_EXTENSION = "gnome_extension"  # GNOME on Wayland, and 2brn's extension isn't answering
NO_WINDOW_LIST = "no_window_list"  # the window list can't be read on this system
# On Wayland the screen itself comes through the ScreenCast portal (capture_wayland), which
# adds: screencast_pending (starting, maybe waiting for the user's answer to the prompt),
# screencast_cancelled (the user said no), screencast_stopped (sharing ended), and
# screencast_unavailable (no portal, or it failed).

# The OS refuses to give the screen: on Windows, while the computer is locked.
SCREEN_UNREADABLE = "screen_unreadable"


class CaptureUnavailable(Exception):
    """Capture must not run: there is no way to see which windows are on screen, and so
    no way to keep excluded apps out of screenshots, or no way to grab the
    screen. ``reason`` (one of the constants above) is what /status reports."""

    def __init__(self, reason: str):
        super().__init__(reason)
        self.reason = reason


def is_wayland_session() -> bool:
    # XWayland sets DISPLAY as well, but X11 clients see only the XWayland windows there.
    return os.environ.get("XDG_SESSION_TYPE") == "wayland" or bool(
        os.environ.get("WAYLAND_DISPLAY")
    )


def _desktops() -> list[str]:
    """The desktops XDG_CURRENT_DESKTOP names, lower-cased (Ubuntu's is "ubuntu:GNOME")."""
    return [d.lower() for d in os.environ.get("XDG_CURRENT_DESKTOP", "").split(":") if d]


@dataclass(frozen=True)
class WindowInfo:
    """A top-level window on Windows or Linux."""

    app_name: str
    title: str
    rect: tuple[int, int, int, int]  # left, top, right, bottom in screen pixels (as mss uses)
    active: bool = False  # the foreground window
    # Windows: the desktop, the taskbar or a see-through overlay, not an app's window
    decoration: bool = False
    # GNOME Wayland: the window's WM_CLASS (a native Wayland app's app id), when app_name
    # is GNOME's name for the app. Exclusions match either name. Empty elsewhere.
    wm_class: str = ""


_logged_once: set[str] = set()


def _first_time(key: str) -> bool:
    """True only on the first call with ``key``; for logging something once."""
    if key in _logged_once:
        return False
    _logged_once.add(key)
    return True


def _active_window() -> WindowInfo | None:
    system = platform.system()
    if system == "Windows":
        return _active_window_windows()
    if system == "Linux":
        return _active_window_x11()
    return None


class _Win32(NamedTuple):
    user32: Any
    kernel32: Any
    version: Any
    dwmapi: Any
    WNDENUMPROC: Any  # the EnumWindows callback type


@functools.cache
def _win32() -> _Win32:
    """The DLLs this module calls, with their signatures declared."""
    import ctypes
    from ctypes import wintypes

    user32 = ctypes.WinDLL("user32")  # type: ignore[attr-defined]
    kernel32 = ctypes.WinDLL("kernel32")  # type: ignore[attr-defined]
    version = ctypes.WinDLL("version")  # type: ignore[attr-defined]
    dwmapi = ctypes.WinDLL("dwmapi")  # type: ignore[attr-defined]
    wndenumproc = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)  # type: ignore[attr-defined]
    user32.EnumWindows.argtypes = [wndenumproc, wintypes.LPARAM]
    user32.EnumWindows.restype = wintypes.BOOL
    user32.EnumChildWindows.argtypes = [wintypes.HWND, wndenumproc, wintypes.LPARAM]
    user32.EnumChildWindows.restype = wintypes.BOOL
    user32.GetClassNameW.argtypes = [wintypes.HWND, wintypes.LPWSTR, ctypes.c_int]
    user32.GetClassNameW.restype = ctypes.c_int
    user32.IsWindowVisible.argtypes = [wintypes.HWND]
    user32.IsWindowVisible.restype = wintypes.BOOL
    user32.GetWindowLongW.argtypes = [wintypes.HWND, ctypes.c_int]
    user32.GetWindowLongW.restype = wintypes.LONG
    user32.IsIconic.argtypes = [wintypes.HWND]
    user32.IsIconic.restype = wintypes.BOOL
    user32.GetForegroundWindow.argtypes = []
    user32.GetForegroundWindow.restype = wintypes.HWND
    user32.GetWindowTextLengthW.argtypes = [wintypes.HWND]
    user32.GetWindowTextLengthW.restype = ctypes.c_int
    user32.GetWindowTextW.argtypes = [wintypes.HWND, wintypes.LPWSTR, ctypes.c_int]
    user32.GetWindowTextW.restype = ctypes.c_int
    user32.GetWindowRect.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.RECT)]
    user32.GetWindowRect.restype = wintypes.BOOL
    user32.GetWindowThreadProcessId.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.DWORD)]
    user32.GetWindowThreadProcessId.restype = wintypes.DWORD
    dwmapi.DwmGetWindowAttribute.argtypes = [
        wintypes.HWND,
        wintypes.DWORD,
        ctypes.c_void_p,
        wintypes.DWORD,
    ]
    dwmapi.DwmGetWindowAttribute.restype = ctypes.c_long  # HRESULT: 0 is success
    kernel32.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
    kernel32.OpenProcess.restype = wintypes.HANDLE
    kernel32.QueryFullProcessImageNameW.argtypes = [
        wintypes.HANDLE,
        wintypes.DWORD,
        wintypes.LPWSTR,
        ctypes.POINTER(wintypes.DWORD),
    ]
    kernel32.QueryFullProcessImageNameW.restype = wintypes.BOOL
    kernel32.CloseHandle.argtypes = [wintypes.HANDLE]
    kernel32.CloseHandle.restype = wintypes.BOOL
    version.GetFileVersionInfoSizeW.argtypes = [wintypes.LPCWSTR, ctypes.POINTER(wintypes.DWORD)]
    version.GetFileVersionInfoSizeW.restype = wintypes.DWORD
    version.GetFileVersionInfoW.argtypes = [
        wintypes.LPCWSTR,
        wintypes.DWORD,
        wintypes.DWORD,
        ctypes.c_void_p,
    ]
    version.GetFileVersionInfoW.restype = wintypes.BOOL
    version.VerQueryValueW.argtypes = [
        ctypes.c_void_p,
        wintypes.LPCWSTR,
        ctypes.POINTER(ctypes.c_void_p),
        ctypes.POINTER(wintypes.UINT),
    ]
    version.VerQueryValueW.restype = wintypes.BOOL
    return _Win32(user32, kernel32, version, dwmapi, wndenumproc)


_PROCESS_QUERY_LIMITED_INFORMATION = 0x1000
_DWMWA_EXTENDED_FRAME_BOUNDS = 9
_DWMWA_CLOAKED = 14
_GWL_EXSTYLE = -20
# WS_EX_TRANSPARENT (clicks go through it), WS_EX_TOOLWINDOW (not in Alt+Tab), WS_EX_NOACTIVATE
_DECORATION_STYLES = 0x20 | 0x80 | 0x08000000


def _active_window_windows() -> WindowInfo | None:
    """The foreground window's title, bounds and owning app."""
    hwnd = _win32().user32.GetForegroundWindow()
    return _window_info_windows(hwnd, active=True) if hwnd else None


def _visible_windows_windows() -> list[WindowInfo]:
    """Every top-level window that can be showing, front to back (EnumWindows' order).

    Skips hidden and minimised windows, and cloaked ones: windows on another virtual
    desktop and suspended Store apps, which Windows keeps "visible" but doesn't draw.
    """
    import ctypes
    from ctypes import wintypes

    api = _win32()
    hwnds: list[int] = []
    if not api.user32.EnumWindows(api.WNDENUMPROC(_collector(hwnds)), 0):
        raise CaptureUnavailable(NO_WINDOW_LIST)
    foreground = api.user32.GetForegroundWindow()
    windows = []
    for hwnd in hwnds:
        if not api.user32.IsWindowVisible(hwnd) or api.user32.IsIconic(hwnd):
            continue
        cloaked = wintypes.DWORD()
        if (
            api.dwmapi.DwmGetWindowAttribute(
                hwnd,
                _DWMWA_CLOAKED,
                ctypes.byref(cloaked),
                ctypes.sizeof(cloaked),
            )
            == 0
            and cloaked.value
        ):
            continue
        win = _window_info_windows(hwnd, active=hwnd == foreground)
        if win:  # None: closed since the list was read
            windows.append(win)
    return windows


def _window_info_windows(hwnd: int, *, active: bool) -> WindowInfo | None:
    """A window's title, bounds and owning app, via user32, dwmapi and kernel32.

    The bounds are in physical pixels, like mss's monitor rects: mss makes the
    process per-monitor DPI aware when it starts. They are the frame DWM draws;
    GetWindowRect also counts the invisible resize border, which spills a maximised
    window a few pixels onto the next monitor, so it's used only if DWM can't say.
    """
    import ctypes
    from ctypes import wintypes

    api = _win32()
    rect = wintypes.RECT()
    if api.dwmapi.DwmGetWindowAttribute(
        hwnd,
        _DWMWA_EXTENDED_FRAME_BOUNDS,
        ctypes.byref(rect),
        ctypes.sizeof(rect),
    ) != 0 and not api.user32.GetWindowRect(hwnd, ctypes.byref(rect)):
        return None
    length = api.user32.GetWindowTextLengthW(hwnd)
    title = ctypes.create_unicode_buffer(length + 1)
    api.user32.GetWindowTextW(hwnd, title, length + 1)
    pid = _window_pid(hwnd)
    window_class = ctypes.create_unicode_buffer(256)
    api.user32.GetClassNameW(hwnd, window_class, 256)
    if window_class.value == "ApplicationFrameWindow":
        pid = _store_app_pid(hwnd, pid)

    app_name = ""
    process = api.kernel32.OpenProcess(_PROCESS_QUERY_LIMITED_INFORMATION, False, pid)
    if process:
        try:
            size = wintypes.DWORD(32768)
            path = ctypes.create_unicode_buffer(size.value)
            if api.kernel32.QueryFullProcessImageNameW(process, 0, path, ctypes.byref(size)):
                app_name = _exe_app_name(path.value)
        finally:
            api.kernel32.CloseHandle(process)
    return WindowInfo(
        app_name,
        title.value,
        (rect.left, rect.top, rect.right, rect.bottom),
        active,
        decoration=bool(api.user32.GetWindowLongW(hwnd, _GWL_EXSTYLE) & _DECORATION_STYLES),
    )


def _collector(hwnds: list[int]) -> Callable[[int, int], bool]:
    """An EnumWindows / EnumChildWindows callback that appends each window to ``hwnds``."""

    def collect(hwnd: int, _lparam: int) -> bool:
        hwnds.append(hwnd)
        return True

    return collect


def _window_pid(hwnd: int) -> int:
    import ctypes
    from ctypes import wintypes

    pid = wintypes.DWORD()
    _win32().user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
    return pid.value


def _store_app_pid(frame: int, host_pid: int) -> int:
    """The process of the Store (UWP) app in an ApplicationFrameWindow.

    Windows draws a Store app's window frame in ApplicationFrameHost.exe, and the app
    itself in a child window (Windows.UI.Core.CoreWindow) owned by the app's process.
    A suspended or minimised app has no such child, and shows no content: the frame
    host's process is kept then.
    """
    api = _win32()
    children: list[int] = []
    api.user32.EnumChildWindows(frame, api.WNDENUMPROC(_collector(children)), 0)
    for child in children:
        pid = _window_pid(child)
        if pid != host_pid:
            return pid
    return host_pid


@functools.lru_cache(maxsize=256)
def _exe_app_name(exe_path: str) -> str:
    """The exe's FileDescription, which is the name Task Manager shows ("Google Chrome"
    for chrome.exe), or the file stem ("chrome") when the exe carries no description."""
    import ctypes
    from ctypes import wintypes

    version = _win32().version
    size = version.GetFileVersionInfoSizeW(exe_path, None)
    if size:
        data = ctypes.create_string_buffer(size)
        value = ctypes.c_void_p()
        length = wintypes.UINT()
        if (
            version.GetFileVersionInfoW(exe_path, 0, size, data)
            and version.VerQueryValueW(
                data, r"\VarFileInfo\Translation", ctypes.byref(value), ctypes.byref(length)
            )
            and length.value >= 4
            and value.value
        ):
            lang, codepage = struct.unpack("<HH", ctypes.string_at(value.value, 4))
            key = f"\\StringFileInfo\\{lang:04x}{codepage:04x}\\FileDescription"
            if (
                version.VerQueryValueW(data, key, ctypes.byref(value), ctypes.byref(length))
                and length.value
                and value.value
            ):
                description = ctypes.wstring_at(value.value, length.value).rstrip("\0").strip()
                if description:
                    return description
    return PureWindowsPath(exe_path).stem


class _X11(NamedTuple):
    display: Any  # an Xlib.display.Display
    XError: type[Exception]  # Xlib.error.XError: the server refused one request (e.g. BadWindow)


_x11_lock = threading.Lock()  # one request at a time on the shared connection
_x11_conn: _X11 | None = None


def _x11() -> _X11:
    """The shared connection to the X server in $DISPLAY, opened on first use."""
    global _x11_conn
    if _x11_conn is None:
        from Xlib import display, error  # pyright: ignore[reportMissingModuleSource]  (Linux only)

        _x11_conn = _X11(display.Display(), error.XError)
    return _x11_conn


def _with_x11[T](read: Callable[[_X11], T]) -> T:
    """Run ``read`` on the shared connection. If it fails other than by the server
    refusing a request (the connection broke, say), drop the connection so the next
    call opens a new one, and let the error through."""
    global _x11_conn
    with _x11_lock:
        try:
            return read(_x11())
        except Exception as exc:
            conn = _x11_conn
            if conn is not None and not isinstance(exc, conn.XError):
                _x11_conn = None
                try:
                    conn.display.close()
                except Exception:
                    pass
            raise


_X11_ANY_PROPERTY_TYPE = 0  # Xlib.X.AnyPropertyType
_X11_IS_VIEWABLE = 2  # Xlib.X.IsViewable: mapped, and so are all its ancestors


def _active_window_x11() -> WindowInfo | None:
    """The active window on an X11 desktop.

    Wayland has no API for reading another app's window, so there is no app info there.
    """
    if is_wayland_session() or not os.environ.get("DISPLAY"):
        if _first_time("no-x11"):
            logger.info(
                "No X11 display (Wayland or none): captures will have no app name or window title"
            )
        return None

    def read(x: _X11) -> WindowInfo | None:
        window_id = _x11_root_windows(x.display, "_NET_ACTIVE_WINDOW")
        if not window_id or not window_id[0]:
            return None
        try:
            return _x11_window(x.display, window_id[0], active=True)[0]
        except x.XError:
            return None  # closed meanwhile

    return _with_x11(read)


def _visible_windows_x11() -> list[WindowInfo]:
    """Every managed window that is showing, front to back, from the window manager's
    stacking list. Skips windows that aren't viewable (minimised, or on another
    workspace) and those the window manager marks hidden."""
    if is_wayland_session():
        raise CaptureUnavailable(WAYLAND)
    if not os.environ.get("DISPLAY"):
        raise CaptureUnavailable(NO_WINDOW_LIST)

    def read(x: _X11) -> list[WindowInfo]:
        stacking = _x11_root_windows(x.display, "_NET_CLIENT_LIST_STACKING")
        if stacking is None:  # no EWMH window manager to ask
            raise CaptureUnavailable(NO_WINDOW_LIST)
        active = (_x11_root_windows(x.display, "_NET_ACTIVE_WINDOW") or [0])[0]
        windows = []
        for window_id in reversed(stacking):  # listed bottom first
            try:
                win, showing = _x11_window(x.display, window_id, active=window_id == active)
            except x.XError:
                continue  # closed since the list was read
            if showing:
                windows.append(win)
        return windows

    return _with_x11(read)


def _x11_root_windows(display: Any, name: str) -> list[int] | None:
    """A window-list property of the root window, or None if it isn't set."""
    prop = display.screen().root.get_full_property(
        display.intern_atom(name), _X11_ANY_PROPERTY_TYPE
    )
    return None if prop is None else [int(w) for w in prop.value]


def _x11_window(display: Any, window_id: int, *, active: bool) -> tuple[WindowInfo, bool]:
    """(the window, whether it is showing). Raises XError if the window is gone."""
    root = display.screen().root
    win = display.create_resource_object("window", window_id)
    geometry = win.get_geometry()
    origin = root.translate_coords(win, 0, 0)  # the window's top-left, in screen pixels
    title = _x11_text(win.get_full_text_property(display.intern_atom("_NET_WM_NAME"))) or _x11_text(
        win.get_full_text_property(display.intern_atom("WM_NAME"))
    )
    wm_class = win.get_wm_class()  # (instance name, class name), or None
    state = win.get_full_property(display.intern_atom("_NET_WM_STATE"), _X11_ANY_PROPERTY_TYPE)
    hidden = state is not None and display.intern_atom("_NET_WM_STATE_HIDDEN") in state.value
    showing = win.get_attributes().map_state == _X11_IS_VIEWABLE and not hidden
    rect = (origin.x, origin.y, origin.x + geometry.width, origin.y + geometry.height)
    return WindowInfo(wm_class[1] if wm_class else "", title, rect, active), showing


def _x11_text(value: str | bytes | None) -> str:
    """A text property as str. python-xlib decodes STRING and UTF8_STRING; anything
    else (COMPOUND_TEXT) comes back as bytes."""
    if isinstance(value, bytes):
        return value.decode("utf-8", errors="replace")
    return value or ""


# GNOME on Wayland: 2brn's GNOME Shell extension exports this method on GNOME Shell's
# own session-bus connection (see ui/gnome-extension/2brn@sasidharangs.github.io).
_GNOME_SHELL = "org.gnome.Shell"
_GNOME_EXTENSION_PATH = "/io/github/sasidharangs/TwoBrn"
_GNOME_EXTENSION_INTERFACE = "io.github.sasidharangs.TwoBrn.Windows"
_DBUS_TIMEOUT_SECONDS = 2.0

_session_bus_lock = threading.Lock()  # one call at a time on the shared connection
_session_bus: Any = None  # a jeepney blocking DBusConnection, opened on first use


def _with_session_bus[T](use: Callable[[Any], T]) -> T:
    """Run ``use`` with the shared session-bus connection (a jeepney blocking
    DBusConnection), opened on first use. If it fails other than by a method replying
    with an error (jeepney's DBusErrorResponse: no such object, say), the connection is
    dropped, so the next call opens a new one, and the error is let through."""
    global _session_bus
    import jeepney  # pyright: ignore[reportMissingImports]  (a Linux-only dependency)
    import jeepney.io.blocking  # pyright: ignore[reportMissingImports]

    with _session_bus_lock:
        try:
            if _session_bus is None:
                _session_bus = jeepney.io.blocking.open_dbus_connection(bus="SESSION")
            return use(_session_bus)
        except jeepney.DBusErrorResponse:
            raise
        except Exception:
            conn, _session_bus = _session_bus, None
            if conn is not None:
                try:
                    conn.close()
                except Exception:
                    pass
            raise


def _dbus_method(
    conn: Any,
    bus_name: str,
    path: str,
    interface: str,
    method: str,
    signature: str | None = None,
    body: tuple = (),
) -> Any:
    """Call a method over ``conn`` and return the reply (a jeepney Message). Raises
    DBusErrorResponse when the method replies with an error."""
    import jeepney  # pyright: ignore[reportMissingImports]

    message = jeepney.new_method_call(
        jeepney.DBusAddress(path, bus_name, interface), method, signature, body
    )
    reply = conn.send_and_get_reply(message, timeout=_DBUS_TIMEOUT_SECONDS)
    jeepney.wrappers.unwrap_msg(reply)
    return reply


def _dbus_call(bus_name: str, path: str, interface: str, method: str) -> tuple:
    """Call a method that takes no arguments on the session bus; return the reply's body."""
    return _with_session_bus(
        lambda conn: _dbus_method(conn, bus_name, path, interface, method).body
    )


def _visible_windows_wayland() -> list[WindowInfo]:
    """The windows showing on a Wayland desktop, from the desktop itself. Where it can't
    be asked, capture is held back (WAYLAND); where asking fails, too (NO_WINDOW_LIST)."""
    desktops = _desktops()
    if "gnome" in desktops:
        return _visible_windows_gnome()
    if "kde" in desktops:
        read, source = _visible_windows_kde, "KWin"
    elif os.environ.get("HYPRLAND_INSTANCE_SIGNATURE"):
        read, source = _visible_windows_hyprland, "Hyprland"
    elif os.environ.get("SWAYSOCK"):
        read, source = _visible_windows_sway, "Sway"
    else:
        if _first_time("unsupported-wayland"):
            logger.warning(
                "2brn can't read the open windows on this Wayland desktop (%s): capture is held back",
                os.environ.get("XDG_CURRENT_DESKTOP") or "unknown",
            )
        raise CaptureUnavailable(WAYLAND)
    try:
        return read()
    except Exception as exc:
        if _first_time(f"window-list-{source}"):
            logger.warning(
                "Can't read the open windows from %s (%s: %s); capture is held back",
                source,
                type(exc).__name__,
                exc,
            )
        raise CaptureUnavailable(NO_WINDOW_LIST) from exc


def _window_rect(x: float, y: float, width: float, height: float) -> tuple[int, int, int, int]:
    """(left, top, right, bottom) from a position and size, in whole pixels."""
    return round(x), round(y), round(x + width), round(y + height)


# KDE Plasma 6: KWin can't be asked for its windows directly, but it runs scripts
# loaded over D-Bus (org.kde.kwin.Scripting), and a script can call D-Bus methods. So
# each tick loads this one-shot script, which sends the visible windows back to this
# daemon's own connection, then unloads it. Plasma 6 scripting API:
# https://develop.kde.org/docs/plasma/kwin/api/
_KWIN = "org.kde.KWin"
_KWIN_SCRIPTING = (_KWIN, "/Scripting", "org.kde.kwin.Scripting")
_KWIN_SCRIPT_NAME = "2brn-window-list"
# REPLY_TO and TOKEN are filled in per call. Reports windows that aren't minimised or
# hidden, on a virtual desktop some screen is showing (or on all of them: an empty
# desktops list means that too) and in the current activity (or all of them), front
# to back.
_KWIN_SCRIPT = """(function () {
    const shown = typeof workspace.currentDesktopForScreen === "function"
        ? workspace.screens.map(screen => workspace.currentDesktopForScreen(screen).id)
        : [workspace.currentDesktop.id];
    const active = workspace.activeWindow;
    const windows = workspace.stackingOrder
        .filter(w => !w.deleted && !w.minimized && !w.hidden
            && (w.onAllDesktops || w.desktops.length === 0 || w.desktops.some(d => shown.includes(d.id)))
            && (w.activities.length === 0 || w.activities.includes(workspace.currentActivity)))
        .reverse()
        .map(w => ({
            app: w.resourceClass,
            title: w.caption,
            x: w.frameGeometry.x,
            y: w.frameGeometry.y,
            width: w.frameGeometry.width,
            height: w.frameGeometry.height,
            focused: active !== null && String(w.internalId) === String(active.internalId),
        }));
    callDBus(REPLY_TO, "/", "", "Windows", TOKEN, JSON.stringify(windows));
})();
"""


def _visible_windows_kde() -> list[WindowInfo]:
    """KDE Plasma (Wayland): the windows KWin reports, front to back. The app name is
    the window's resource class: its Wayland app id, or its WM_CLASS class under
    XWayland."""
    return [
        WindowInfo(
            w["app"],
            w["title"],
            _window_rect(w["x"], w["y"], w["width"], w["height"]),
            bool(w["focused"]),
        )
        for w in _with_session_bus(_kwin_windows)
    ]


def _kwin_windows(conn: Any) -> list[dict]:
    """Load the window-list script into KWin, run it, and wait for its answer. Only an
    answer from KWin itself, carrying this call's token, is taken."""
    import jeepney  # pyright: ignore[reportMissingImports]

    token = secrets.token_hex(8)
    script = _KWIN_SCRIPT.replace("REPLY_TO", json.dumps(conn.unique_name)).replace(
        "TOKEN", json.dumps(token)
    )
    answers = jeepney.MatchRule(type="method_call", member="Windows")
    # KWin reads the file in run(), possibly after replying to it: keep it until the answer.
    with (
        tempfile.NamedTemporaryFile("w", prefix="2brn-kwin-", suffix=".js") as file,
        conn.filter(answers, bufsize=8) as inbox,
    ):
        file.write(script)
        file.flush()
        _dbus_method(
            conn, *_KWIN_SCRIPTING, "unloadScript", "s", (_KWIN_SCRIPT_NAME,)
        )  # left by a failed tick
        loaded = _dbus_method(
            conn, *_KWIN_SCRIPTING, "loadScript", "ss", (file.name, _KWIN_SCRIPT_NAME)
        )
        (script_id,) = loaded.body
        if script_id < 0:
            raise RuntimeError("KWin didn't load the window-list script")
        kwin = loaded.header.fields[jeepney.HeaderFields.sender]
        try:
            _dbus_method(conn, _KWIN, f"/Scripting/Script{script_id}", "org.kde.kwin.Script", "run")
            deadline = time.monotonic() + _DBUS_TIMEOUT_SECONDS
            while True:
                answer = conn.recv_until_filtered(
                    inbox, timeout=max(0.0, deadline - time.monotonic())
                )
                conn.send(jeepney.new_method_return(answer))
                if answer.header.fields.get(jeepney.HeaderFields.sender) == kwin and answer.body[
                    :1
                ] == (token,):
                    return json.loads(answer.body[1])
        finally:
            _dbus_method(conn, *_KWIN_SCRIPTING, "unloadScript", "s", (_KWIN_SCRIPT_NAME,))


_IPC_TIMEOUT_SECONDS = 2.0


def _unix_socket(path: str) -> socket.socket:
    sock = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)  # pyright: ignore[reportAttributeAccessIssue]  (not on Windows)
    sock.settimeout(_IPC_TIMEOUT_SECONDS)
    try:
        sock.connect(path)
    except BaseException:
        sock.close()
        raise
    return sock


def _recv_exactly(sock: socket.socket, size: int) -> bytes:
    data = b""
    while len(data) < size:
        chunk = sock.recv(size - len(data))
        if not chunk:
            raise ConnectionError("the socket closed mid-reply")
        data += chunk
    return data


# Sway: its i3-compatible IPC on $SWAYSOCK. A message is "i3-ipc", the payload length
# and the message type (native-endian 32-bit ints), then the payload; replies have the
# same header. https://man.archlinux.org/man/sway-ipc.7
_I3_IPC_MAGIC = b"i3-ipc"
_I3_IPC_HEADER = struct.Struct("=6sII")
_SWAY_GET_TREE = 4


def _sway_ipc(message_type: int) -> Any:
    with _unix_socket(os.environ["SWAYSOCK"]) as sock:
        sock.sendall(_I3_IPC_HEADER.pack(_I3_IPC_MAGIC, 0, message_type))
        magic, length, _ = _I3_IPC_HEADER.unpack(_recv_exactly(sock, _I3_IPC_HEADER.size))
        if magic != _I3_IPC_MAGIC:
            raise ValueError("not a Sway IPC reply")
        return json.loads(_recv_exactly(sock, length))


def _visible_windows_sway() -> list[WindowInfo]:
    """Sway: every window Sway reports as visible (on a workspace that's showing, and
    not a hidden tab or stack member), from GET_TREE. The app name is the Wayland app
    id, or the WM_CLASS class for an XWayland window."""
    windows = []
    nodes = [_sway_ipc(_SWAY_GET_TREE)]
    while nodes:
        node = nodes.pop()
        nodes += node.get("nodes", []) + node.get("floating_nodes", [])
        if node.get("visible"):  # only windows ("views") have "visible"
            app = node.get("app_id") or (node.get("window_properties") or {}).get("class") or ""
            rect = node["rect"]
            windows.append(
                WindowInfo(
                    app,
                    node.get("name") or "",
                    _window_rect(rect["x"], rect["y"], rect["width"], rect["height"]),
                    bool(node.get("focused")),
                )
            )
    return windows


# Hyprland: its request socket answers one request per connection, then closes.
# "j/" asks for JSON. https://wiki.hypr.land/IPC/
def _hyprland_ipc(request: str) -> Any:
    path = Path(
        os.environ["XDG_RUNTIME_DIR"],
        "hypr",
        os.environ["HYPRLAND_INSTANCE_SIGNATURE"],
        ".socket.sock",
    )
    with _unix_socket(str(path)) as sock:
        sock.sendall(request.encode())
        data = b""
        while chunk := sock.recv(65536):
            data += chunk
    return json.loads(data)


def _visible_windows_hyprland() -> list[WindowInfo]:
    """Hyprland: mapped windows that aren't hidden (a background tab of a group), on a
    workspace some monitor is showing (a special workspace too), or pinned. The app name
    is the window's class: its Wayland app id, or WM_CLASS under XWayland."""
    shown = set()
    for monitor in _hyprland_ipc("j/monitors"):
        for key in ("activeWorkspace", "specialWorkspace"):
            name = (monitor.get(key) or {}).get("name")
            if name:
                shown.add(name)
    return [
        WindowInfo(
            c["class"],
            c["title"],
            _window_rect(*c["at"], *c["size"]),
            c.get("focusHistoryID") == 0,
        )
        for c in _hyprland_ipc("j/clients")
        if c["mapped"] and not c["hidden"] and (c["workspace"]["name"] in shown or c.get("pinned"))
    ]


def _visible_windows_gnome() -> list[WindowInfo]:
    """GNOME on Wayland: the windows 2brn's GNOME extension reports, which are those on
    the active workspace that aren't minimised. Without the extension answering, capture
    is held back (GNOME_EXTENSION)."""
    try:
        (reply,) = _dbus_call(
            _GNOME_SHELL, _GNOME_EXTENSION_PATH, _GNOME_EXTENSION_INTERFACE, "List"
        )
    except Exception as exc:
        if _first_time("gnome-extension"):
            logger.warning(
                "2brn's GNOME extension isn't answering (%s: %s): capture is held back until "
                "it is installed and on (Settings > Run setup again, then log out and back in)",
                type(exc).__name__,
                exc,
            )
        raise CaptureUnavailable(GNOME_EXTENSION) from exc
    return [
        WindowInfo(
            app_name=w["app"],
            title=w["title"],
            rect=(w["x"], w["y"], w["x"] + w["width"], w["y"] + w["height"]),
            active=bool(w["focused"]),
            wm_class=w["wm_class"],
        )
        for w in json.loads(reply)
    ]


def _app_for_monitor_from_list(monitor_rect: dict, windows: list[WindowInfo]) -> tuple[str, str]:
    """Windows/Linux: the foreground window's app info if its centre is on this monitor.
    Otherwise, on Windows, that of the largest window there (the front one if two tie)."""
    for win in windows:
        if not win.active:
            continue
        left, top, right, bottom = win.rect
        x, y = (left + right) // 2, (top + bottom) // 2
        if (
            monitor_rect["left"] <= x < monitor_rect["left"] + monitor_rect["width"]
            and monitor_rect["top"] <= y < monitor_rect["top"] + monitor_rect["height"]
        ):
            return win.app_name, win.title
    if platform.system() != "Windows":
        return "", ""
    best, best_area = ("", ""), 0.0
    for win in windows:
        # Active: it's centred on another monitor, so it only spills onto this one.
        if win.active or win.decoration or not win.title:
            continue
        left, top, right, bottom = win.rect
        area = _rect_overlap(
            {"X": left, "Y": top, "Width": right - left, "Height": bottom - top}, monitor_rect
        )
        if area > best_area:
            best, best_area = (win.app_name, win.title), area
    return best


def _rect_overlap(w_bounds: dict, monitor: dict) -> float:
    """Return the intersection area (px²) between a Quartz window bounds dict and an mss monitor dict."""
    wx1, wy1 = w_bounds["X"], w_bounds["Y"]
    wx2, wy2 = wx1 + w_bounds["Width"], wy1 + w_bounds["Height"]
    mx1, my1 = monitor["left"], monitor["top"]
    mx2, my2 = mx1 + monitor["width"], my1 + monitor["height"]
    return max(0.0, min(wx2, mx2) - max(wx1, mx1)) * max(0.0, min(wy2, my2) - max(wy1, my1))


def get_windows_snapshot() -> list:
    """Fetch the windows get_app_for_monitor() and windows_on_monitor() need, once per
    cycle: on macOS every on-screen Quartz window, on Windows and Linux every window
    that can be showing, as WindowInfo.

    Raises CaptureUnavailable when the list can't be read (a Wayland desktop 2brn can't
    read it on, GNOME without 2brn's extension, no window manager, an OS error): without
    it, excluded apps can't be kept out of a screenshot, so the caller must not capture.
    """
    try:
        system = platform.system()
        if system == "Darwin":
            import Quartz  # type: ignore[import-untyped]

            return list(
                Quartz.CGWindowListCopyWindowInfo(  # type: ignore[attr-defined]
                    Quartz.kCGWindowListOptionOnScreenOnly  # type: ignore[attr-defined]
                    | Quartz.kCGWindowListExcludeDesktopElements,  # type: ignore[attr-defined]
                    Quartz.kCGNullWindowID,  # type: ignore[attr-defined]
                )
            )
        if system == "Windows":
            return _visible_windows_windows()
        if system == "Linux":
            return _visible_windows_wayland() if is_wayland_session() else _visible_windows_x11()
    except CaptureUnavailable:
        raise
    except Exception as exc:
        if _first_time("no-window-list"):
            logger.warning(
                "Can't read the list of open windows (%s: %s); capture is held back",
                type(exc).__name__,
                exc,
            )
        raise CaptureUnavailable(NO_WINDOW_LIST) from exc
    raise CaptureUnavailable(NO_WINDOW_LIST)


# Quartz window layers: 0 is normal windows, up to 19 floating and utility panels;
# 24 and 25 are the menu bar and its status items (which every menu-bar app has, so
# counting them would block capture whenever, say, a password manager is running).
_MENU_BAR_LAYER = 24
_MIN_WINDOW_SIDE = 10  # px: smaller on-screen windows are invisible helpers


def windows_on_monitor(monitor_rect: dict, windows: list) -> list[tuple[str, str]]:
    """(app_name, window_title) of every window showing on the monitor, not just the
    largest, so a small window in front of a big one is seen too. A GNOME Wayland window
    is listed under both its names (app_name and wm_class), so an exclusion of either
    one applies."""
    if platform.system() != "Darwin":
        found = []
        for win in windows:
            left, top, right, bottom = win.rect
            bounds = {"X": left, "Y": top, "Width": right - left, "Height": bottom - top}
            if min(bounds["Width"], bounds["Height"]) >= _MIN_WINDOW_SIDE and _rect_overlap(
                bounds, monitor_rect
            ):
                found.append((win.app_name, win.title))
                if win.wm_class and win.wm_class != win.app_name:
                    found.append((win.wm_class, win.title))
        return found
    found = []
    for w in windows:
        bounds = w.get("kCGWindowBounds")
        if (
            not bounds
            or not 0 <= w.get("kCGWindowLayer", 0) < _MENU_BAR_LAYER
            or w.get("kCGWindowAlpha", 1) == 0
            or min(bounds["Width"], bounds["Height"]) < _MIN_WINDOW_SIDE
            or _rect_overlap(bounds, monitor_rect) == 0
        ):
            continue
        found.append((w.get("kCGWindowOwnerName") or "", w.get("kCGWindowName") or ""))
    return found


# Parts of macOS that keep invisible windows over a whole screen (Notification Center,
# Stage Manager). By bundle ID, because their names are translated.
_MAC_OVERLAY_APPS = {"com.apple.notificationcenterui", "com.apple.WindowManager"}


def _is_mac_overlay(window: Any) -> bool:
    from AppKit import NSRunningApplication  # type: ignore

    app = NSRunningApplication.runningApplicationWithProcessIdentifier_(
        window.get("kCGWindowOwnerPID", 0)
    )
    return app is not None and app.bundleIdentifier() in _MAC_OVERLAY_APPS


def get_app_for_monitor(monitor_rect: dict, windows: list) -> tuple[str, str]:
    """Return (app_name, window_title) of the dominant window on the given monitor.

    Iterates the pre-fetched window snapshot and picks the window with the largest
    overlap area with `monitor_rect` (an mss monitor dict with keys left/top/width/height).
    Skips desktop layers (< 0), overlay/menu-bar layers (> 25) and macOS's own overlays.
    kCGWindowName may be None for Electron apps — returns "" for title in that case.
    Falls back to get_active_app() if windows is empty or no overlap is found.
    On Windows and Linux the foreground window labels the monitor that contains its centre.
    Every other monitor gets its largest window on Windows, and ("", "") on Linux.
    """
    if platform.system() != "Darwin":
        return _app_for_monitor_from_list(monitor_rect, windows)
    if not windows:
        return get_active_app()

    best_app, best_title, best_area = "", "", 0.0
    for w in windows:
        layer = w.get("kCGWindowLayer", 0)
        if layer < 0 or layer > 25:
            continue
        bounds = w.get("kCGWindowBounds")
        if not bounds:
            continue
        area = _rect_overlap(bounds, monitor_rect)
        if area > best_area and not _is_mac_overlay(w):
            best_area = area
            best_app = w.get("kCGWindowOwnerName") or ""
            best_title = w.get("kCGWindowName") or ""

    if best_app:
        return best_app, best_title
    return get_active_app()


_wayland_capture: Any = None  # capture_wayland.screencast.WaylandCapture, on Wayland


def _wayland() -> Any:
    global _wayland_capture
    if _wayland_capture is None:
        from brn_daemon.capture_wayland.screencast import WaylandCapture

        _wayland_capture = WaylandCapture()
    return _wayland_capture


def start_wayland_capture() -> None:
    """On Wayland, start the ScreenCast portal session unless it's running or starting
    (at daemon start, and on Resume after it stopped or the user cancelled)."""
    if is_wayland_session():
        _wayland().start()


def stop_wayland_capture() -> None:
    if _wayland_capture is not None:
        _wayland_capture.close()


def capture_all_monitors_with_rects() -> list[tuple[int, "Image.Image", dict]]:
    """Grab every monitor: (monitor_index, PIL.Image, monitor_rect) each, where
    monitor_rect has left/top/width/height for the overlap checks.

    On Wayland the frames come from the ScreenCast portal (CaptureUnavailable while it
    isn't running; a monitor with no frame yet is left out), and the rects are the
    portal's logical ones, like the window rects. Elsewhere mss grabs them (on Wayland it
    gets black frames).
    """
    if is_wayland_session():
        return _wayland().grab()
    results = []
    # A new grabber each time: mss reads the list of displays once per instance, and on
    # Windows an instance must be closed on the thread that made it.
    try:
        with mss.MSS() as sct:
            for idx, monitor in enumerate(sct.monitors[1:], start=1):
                raw = sct.grab(monitor)
                img = Image.frombytes("RGB", raw.size, raw.bgra, "raw", "BGRX")
                results.append((idx, img, dict(monitor)))
    except mss.exception.ScreenShotError as exc:
        raise CaptureUnavailable(SCREEN_UNREADABLE) from exc
    return results


# ── Monitor names ────────────────────────────────────────────────────────────
#
# Best effort, for the Timeline's lane labels: the name the OS gives each monitor
# (macOS: NSScreen's localized name; Windows: the model name in the monitor's EDID,
# else its device string; X11: the EDID model, else the RandR output name). Each OS
# screen is matched to an mss monitor by its rect, or failing that by its size alone.
# None wherever there's no match or no name (Wayland, an old capture, a failed lookup).


class _Screen(NamedTuple):
    name: str | None
    left: int  # top-left origin, in mss's coordinates
    top: int
    width: int
    height: int


_monitor_names_cache: tuple[tuple, list[str | None]] | None = None


def monitor_names(rects: list[dict]) -> list[str | None]:
    """The name of each monitor whose rect capture_all_monitors_with_rects returned, in
    the same order. Looked up again only when the monitor layout changes. Never raises:
    a failed lookup is logged once and gives no names."""
    global _monitor_names_cache
    layout = tuple((r["left"], r["top"], r["width"], r["height"]) for r in rects)
    if _monitor_names_cache is None or _monitor_names_cache[0] != layout:
        try:
            screens = _screens()
        except Exception:
            if _first_time("monitor-names"):
                logger.warning("Can't read monitor names: captures will have none", exc_info=True)
            screens = []
        _monitor_names_cache = (layout, [_screen_name(r, screens) for r in rects])
    return _monitor_names_cache[1]


def _screen_name(rect: dict, screens: list[_Screen]) -> str | None:
    geometry = (rect["left"], rect["top"], rect["width"], rect["height"])
    for screen in screens:
        if screen[1:] == geometry:
            return screen.name
    same_size = {s.name for s in screens if (s.width, s.height) == geometry[2:]}
    return same_size.pop() if len(same_size) == 1 else None


def _screens() -> list[_Screen]:
    system = platform.system()
    if system == "Darwin":
        return _screens_macos()
    if system == "Windows":
        return _screens_windows()
    if system == "Linux" and not is_wayland_session() and os.environ.get("DISPLAY"):
        return _screens_x11()
    return []


def _screens_macos() -> list[_Screen]:
    from AppKit import NSScreen  # type: ignore

    screens = NSScreen.screens()
    if not screens:
        return []
    # NSScreen frames have a bottom-left origin on the primary screen (the first one);
    # mss's have a top-left one, so flip y about the primary screen's height.
    primary_height = screens[0].frame().size.height
    result = []
    for screen in screens:
        frame = screen.frame()
        result.append(
            _Screen(
                str(screen.localizedName()) or None,
                int(frame.origin.x),
                int(primary_height - frame.origin.y - frame.size.height),
                int(frame.size.width),
                int(frame.size.height),
            )
        )
    return result


_EDID_MONITOR_NAME = 0xFC  # the display descriptor tag that holds the model name


def _edid_model(edid: bytes) -> str | None:
    """The monitor name in an EDID base block, from its four 18-byte descriptors."""
    for offset in (54, 72, 90, 108):
        descriptor = edid[offset : offset + 18]
        if (
            len(descriptor) == 18
            and descriptor[:3] == b"\0\0\0"
            and descriptor[3] == _EDID_MONITOR_NAME
        ):
            return descriptor[5:].split(b"\n")[0].decode("cp437").strip() or None
    return None


_EDD_GET_DEVICE_INTERFACE_NAME = 1  # EnumDisplayDevicesW: DeviceID is the monitor's device path


def _screens_windows() -> list[_Screen]:
    import ctypes
    from ctypes import wintypes

    class MONITORINFOEXW(ctypes.Structure):
        _fields_ = [
            ("cbSize", wintypes.DWORD),
            ("rcMonitor", wintypes.RECT),
            ("rcWork", wintypes.RECT),
            ("dwFlags", wintypes.DWORD),
            ("szDevice", wintypes.WCHAR * 32),
        ]

    class DISPLAY_DEVICEW(ctypes.Structure):
        _fields_ = [
            ("cb", wintypes.DWORD),
            ("DeviceName", wintypes.WCHAR * 32),
            ("DeviceString", wintypes.WCHAR * 128),
            ("StateFlags", wintypes.DWORD),
            ("DeviceID", wintypes.WCHAR * 128),
            ("DeviceKey", wintypes.WCHAR * 128),
        ]

    user32 = ctypes.WinDLL("user32")  # type: ignore[attr-defined]
    monitorenumproc = ctypes.WINFUNCTYPE(  # type: ignore[attr-defined]
        wintypes.BOOL,
        wintypes.HMONITOR,
        wintypes.HDC,
        ctypes.POINTER(wintypes.RECT),
        wintypes.LPARAM,
    )
    user32.EnumDisplayMonitors.argtypes = [
        wintypes.HDC,
        ctypes.c_void_p,
        monitorenumproc,
        wintypes.LPARAM,
    ]
    user32.GetMonitorInfoW.argtypes = [wintypes.HMONITOR, ctypes.POINTER(MONITORINFOEXW)]
    user32.EnumDisplayDevicesW.argtypes = [
        wintypes.LPCWSTR,
        wintypes.DWORD,
        ctypes.POINTER(DISPLAY_DEVICEW),
        wintypes.DWORD,
    ]

    handles: list[int] = []

    def collect(handle: int, *_: Any) -> bool:
        handles.append(handle)
        return True

    user32.EnumDisplayMonitors(None, None, monitorenumproc(collect), 0)
    result = []
    for handle in handles:
        info = MONITORINFOEXW(cbSize=ctypes.sizeof(MONITORINFOEXW))
        if not user32.GetMonitorInfoW(handle, ctypes.byref(info)):
            continue
        device = DISPLAY_DEVICEW(cb=ctypes.sizeof(DISPLAY_DEVICEW))
        name = None
        if user32.EnumDisplayDevicesW(
            info.szDevice, 0, ctypes.byref(device), _EDD_GET_DEVICE_INTERFACE_NAME
        ):
            name = _edid_model(_edid_windows(device.DeviceID)) or device.DeviceString or None
        r = info.rcMonitor
        result.append(_Screen(name, r.left, r.top, r.right - r.left, r.bottom - r.top))
    return result


def _edid_windows(device_id: str) -> bytes:
    r"""A monitor's EDID from the registry, found by its device path
    (``\\?\DISPLAY#GSM5B09#5&1234&0&UID4353#{...}``); empty if it isn't there."""
    import winreg

    parts = device_id.split("#")
    if len(parts) < 3:
        return b""
    path = rf"SYSTEM\CurrentControlSet\Enum\DISPLAY\{parts[1]}\{parts[2]}\Device Parameters"
    try:
        with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, path) as key:  # type: ignore[attr-defined]
            return bytes(winreg.QueryValueEx(key, "EDID")[0])  # type: ignore[attr-defined]
    except OSError:
        return b""


def _screens_x11() -> list[_Screen]:
    def read(x: _X11) -> list[_Screen]:
        display = x.display
        resources = display.screen().root.xrandr_get_screen_resources_current()
        edid_atom = display.intern_atom("EDID")
        result = []
        for output in resources.outputs:
            info = display.xrandr_get_output_info(output, resources.config_timestamp)
            if not info.crtc:
                continue  # not lit
            crtc = display.xrandr_get_crtc_info(info.crtc, resources.config_timestamp)
            edid = display.xrandr_get_output_property(
                output, edid_atom, _X11_ANY_PROPERTY_TYPE, 0, 64
            )
            name = _edid_model(bytes(edid.value or [])) or _x11_text(info.name) or None
            result.append(_Screen(name, crtc.x, crtc.y, crtc.width, crtc.height))
        return result

    return _with_x11(read)


def save_screenshot(
    image: Image.Image, *, key: bytes | None = None, monitor_index: int = 0
) -> Path:
    """Save screenshot as JPEG under ``~/.2brn/screenshots/YYYY/MM/DD/<ts>_m<n>.jpg``.

    The monitor index is part of the filename so simultaneous multi-monitor saves
    in the same microsecond can't overwrite each other. When ``key`` is provided
    the JPEG bytes are encrypted with AES-256-GCM and written with a ``.jpg.enc``
    suffix. The encryption format is defined in ``brn_daemon.encryption``.
    """
    now = datetime.now(UTC)
    dir_path = (
        get_brn_home()
        / "screenshots"
        / now.strftime("%Y")
        / now.strftime("%m")
        / now.strftime("%d")
    )
    dir_path.mkdir(parents=True, exist_ok=True)
    stem = f"{now.strftime('%H%M%S_%f')}_m{monitor_index}"

    if key is None:
        file_path = dir_path / f"{stem}.jpg"
        image.save(file_path, "JPEG", quality=80)
        return file_path

    # Encrypted path: render JPEG into memory, encrypt, write blob.
    from brn_daemon.encryption import ENCRYPTED_EXT, encrypt_bytes

    buf = io.BytesIO()
    image.save(buf, "JPEG", quality=80)
    blob = encrypt_bytes(buf.getvalue(), key)
    file_path = dir_path / f"{stem}{ENCRYPTED_EXT}"
    file_path.write_bytes(blob)
    return file_path
