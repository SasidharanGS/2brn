import functools
import io
import logging
import os
import platform
import re
import struct
import subprocess
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path, PureWindowsPath
from typing import Any

import mss
from PIL import Image

from brn_daemon.db import get_brn_home

logger = logging.getLogger(__name__)

# Persistent mss instance — avoids CoreGraphics/D3D re-initialisation overhead on every tick.
# mss is not thread-safe; all calls must remain on the same thread (the asyncio event loop
# uses run_in_executor for CPU work, but capture itself stays on the main thread via the loop).
_mss_instance: Any = None


def _get_mss() -> Any:
    """Return the shared mss instance, creating it on first call."""
    global _mss_instance
    if _mss_instance is None:
        _mss_instance = mss.mss()
    return _mss_instance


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
                    Quartz.kCGWindowListOptionOnScreenOnly | Quartz.kCGWindowListExcludeDesktopElements,  # type: ignore[attr-defined]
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


# ── Windows and Linux: the foreground window only ────────────────────────────
#
# Neither OS has a cheap equivalent of Quartz's "every on-screen window with its
# owner and bounds", so off macOS the per-tick snapshot is just the foreground
# window. It is attributed to the monitor that contains its centre; the other
# monitors get no app info for that tick.


@dataclass(frozen=True)
class ActiveWindow:
    """The foreground window on Windows or Linux (X11)."""

    app_name: str
    title: str
    rect: tuple[int, int, int, int]  # left, top, right, bottom in screen pixels (as mss uses)


_logged_once: set[str] = set()


def _first_time(key: str) -> bool:
    """True only on the first call with ``key``; for logging something once."""
    if key in _logged_once:
        return False
    _logged_once.add(key)
    return True


def _active_window() -> ActiveWindow | None:
    system = platform.system()
    if system == "Windows":
        return _active_window_windows()
    if system == "Linux":
        return _active_window_x11()
    return None


@functools.cache
def _win32() -> tuple[Any, Any, Any]:
    """(user32, kernel32, version) DLLs with the signatures this module calls."""
    import ctypes
    from ctypes import wintypes

    user32 = ctypes.WinDLL("user32")  # type: ignore[attr-defined]
    kernel32 = ctypes.WinDLL("kernel32")  # type: ignore[attr-defined]
    version = ctypes.WinDLL("version")  # type: ignore[attr-defined]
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
    kernel32.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
    kernel32.OpenProcess.restype = wintypes.HANDLE
    kernel32.QueryFullProcessImageNameW.argtypes = [
        wintypes.HANDLE, wintypes.DWORD, wintypes.LPWSTR, ctypes.POINTER(wintypes.DWORD),
    ]
    kernel32.QueryFullProcessImageNameW.restype = wintypes.BOOL
    kernel32.CloseHandle.argtypes = [wintypes.HANDLE]
    kernel32.CloseHandle.restype = wintypes.BOOL
    version.GetFileVersionInfoSizeW.argtypes = [wintypes.LPCWSTR, ctypes.POINTER(wintypes.DWORD)]
    version.GetFileVersionInfoSizeW.restype = wintypes.DWORD
    version.GetFileVersionInfoW.argtypes = [
        wintypes.LPCWSTR, wintypes.DWORD, wintypes.DWORD, ctypes.c_void_p,
    ]
    version.GetFileVersionInfoW.restype = wintypes.BOOL
    version.VerQueryValueW.argtypes = [
        ctypes.c_void_p, wintypes.LPCWSTR,
        ctypes.POINTER(ctypes.c_void_p), ctypes.POINTER(wintypes.UINT),
    ]
    version.VerQueryValueW.restype = wintypes.BOOL
    return user32, kernel32, version


_PROCESS_QUERY_LIMITED_INFORMATION = 0x1000


def _active_window_windows() -> ActiveWindow | None:
    """The foreground window's title, bounds and owning app, via user32 and kernel32.

    The bounds are in physical pixels, like mss's monitor rects: mss makes the
    process per-monitor DPI aware when it starts.
    """
    import ctypes
    from ctypes import wintypes

    user32, kernel32, _ = _win32()
    hwnd = user32.GetForegroundWindow()
    if not hwnd:
        return None
    rect = wintypes.RECT()
    if not user32.GetWindowRect(hwnd, ctypes.byref(rect)):
        return None
    length = user32.GetWindowTextLengthW(hwnd)
    title = ctypes.create_unicode_buffer(length + 1)
    user32.GetWindowTextW(hwnd, title, length + 1)
    pid = wintypes.DWORD()
    user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))

    app_name = ""
    process = kernel32.OpenProcess(_PROCESS_QUERY_LIMITED_INFORMATION, False, pid.value)
    if process:
        try:
            size = wintypes.DWORD(32768)
            path = ctypes.create_unicode_buffer(size.value)
            if kernel32.QueryFullProcessImageNameW(process, 0, path, ctypes.byref(size)):
                app_name = _exe_app_name(path.value)
        finally:
            kernel32.CloseHandle(process)
    return ActiveWindow(app_name, title.value, (rect.left, rect.top, rect.right, rect.bottom))


@functools.lru_cache(maxsize=256)
def _exe_app_name(exe_path: str) -> str:
    """The exe's FileDescription, which is the name Task Manager shows ("Google Chrome"
    for chrome.exe), or the file stem ("chrome") when the exe carries no description."""
    import ctypes
    from ctypes import wintypes

    _, _, version = _win32()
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


def _active_window_x11() -> ActiveWindow | None:
    """The active window on an X11 desktop, via the xprop and xwininfo tools.

    Wayland has no API for reading another app's window, so there is no app info there.
    """
    if os.environ.get("XDG_SESSION_TYPE") == "wayland" or not os.environ.get("DISPLAY"):
        if _first_time("no-x11"):
            logger.info("No X11 display (Wayland or none): captures will have no app name or window title")
        return None
    try:
        active = _run_x11_tool("xprop", "-root", "_NET_ACTIVE_WINDOW")
        match = re.search(r"window id # (0x[0-9a-fA-F]+)", active)
        if not match or int(match.group(1), 16) == 0:
            return None
        window_id = match.group(1)
        props = _parse_xprop(_run_x11_tool("xprop", "-id", window_id, "_NET_WM_NAME", "WM_NAME", "WM_CLASS"))
        rect = _parse_xwininfo(_run_x11_tool("xwininfo", "-id", window_id))
    except FileNotFoundError:
        if _first_time("no-x11-tools"):
            logger.info("xprop or xwininfo not found (install x11-utils): captures will have no app name or window title")
        return None
    if rect is None:
        return None
    title = (props.get("_NET_WM_NAME") or props.get("WM_NAME") or [""])[0]
    wm_class = props.get("WM_CLASS", [])  # [instance name, class name]
    app_name = wm_class[1] if len(wm_class) >= 2 else ""
    return ActiveWindow(app_name, title, rect)


def _run_x11_tool(*args: str) -> str:
    return subprocess.run(
        args, capture_output=True, encoding="utf-8", errors="replace", timeout=2, check=True,
    ).stdout


_XPROP_LINE = re.compile(r"^(\w+)(?:\([^)]*\))? = (.*)$")
_XPROP_STRING = re.compile(r'"((?:[^"\\]|\\.)*)"')
_XPROP_ESCAPE = re.compile(rb"\\([0-7]{3}|.)", re.DOTALL)


def _parse_xprop(output: str) -> dict[str, list[str]]:
    """Map each property in xprop output to its list of string values.

    xprop prints ``NAME(TYPE) = "a", "b"``, escaping quotes and backslashes and,
    outside a UTF-8 locale, non-ASCII bytes as octal (``\\342\\200\\224``).
    Properties the window lacks print ``NAME:  not found.`` and are left out.
    """
    props: dict[str, list[str]] = {}
    for line in output.splitlines():
        match = _XPROP_LINE.match(line)
        if match:
            props[match.group(1)] = [_xprop_unescape(s) for s in _XPROP_STRING.findall(match.group(2))]
    return props


def _xprop_unescape(value: str) -> str:
    def unescape(match: re.Match[bytes]) -> bytes:
        escaped = match.group(1)
        return bytes([int(escaped, 8)]) if len(escaped) == 3 else escaped

    return _XPROP_ESCAPE.sub(unescape, value.encode("utf-8")).decode("utf-8", errors="replace")


def _parse_xwininfo(output: str) -> tuple[int, int, int, int] | None:
    """(left, top, right, bottom) of the window in root-window coordinates."""
    fields = dict(re.findall(r"^\s*(Absolute upper-left [XY]|Width|Height):\s+(-?\d+)", output, re.MULTILINE))
    try:
        left, top = int(fields["Absolute upper-left X"]), int(fields["Absolute upper-left Y"])
        return left, top, left + int(fields["Width"]), top + int(fields["Height"])
    except KeyError:
        return None


def _foreground_app_for_monitor(monitor_rect: dict, windows: list) -> tuple[str, str]:
    """Windows/Linux: the foreground window's app info if its centre is on this monitor."""
    for win in windows:
        left, top, right, bottom = win.rect
        x, y = (left + right) // 2, (top + bottom) // 2
        if (
            monitor_rect["left"] <= x < monitor_rect["left"] + monitor_rect["width"]
            and monitor_rect["top"] <= y < monitor_rect["top"] + monitor_rect["height"]
        ):
            return win.app_name, win.title
    return "", ""


def _rect_overlap(w_bounds: dict, monitor: dict) -> float:
    """Return the intersection area (px²) between a Quartz window bounds dict and an mss monitor dict."""
    wx1, wy1 = w_bounds["X"], w_bounds["Y"]
    wx2, wy2 = wx1 + w_bounds["Width"], wy1 + w_bounds["Height"]
    mx1, my1 = monitor["left"], monitor["top"]
    mx2, my2 = mx1 + monitor["width"], my1 + monitor["height"]
    return max(0.0, min(wx2, mx2) - max(wx1, mx1)) * max(0.0, min(wy2, my2) - max(wy1, my1))


def get_windows_snapshot() -> list:
    """Fetch the windows get_app_for_monitor() needs, once per cycle. Returns [] on error.
    On macOS that is every on-screen Quartz window; on Windows and Linux (X11) it is the
    foreground window as an ActiveWindow, or [] when there is none or no way to ask.
    Call once outside the monitor loop and pass the result to get_app_for_monitor().
    """
    if platform.system() != "Darwin":
        try:
            win = _active_window()
        except Exception as exc:
            logger.debug("Could not get active window: %s", exc)
            return []
        return [win] if win else []
    try:
        import Quartz  # type: ignore[import-untyped]
        return list(Quartz.CGWindowListCopyWindowInfo(  # type: ignore[attr-defined]
            Quartz.kCGWindowListOptionOnScreenOnly | Quartz.kCGWindowListExcludeDesktopElements,  # type: ignore[attr-defined]
            Quartz.kCGNullWindowID,  # type: ignore[attr-defined]
        ))
    except Exception:
        return []


# Quartz window layers: 0 is normal windows, up to 19 floating and utility panels;
# 24 and 25 are the menu bar and its status items (which every menu-bar app has, so
# counting them would block capture whenever, say, a password manager is running).
_MENU_BAR_LAYER = 24
_MIN_WINDOW_SIDE = 10  # px: smaller on-screen windows are invisible helpers


def windows_on_monitor(monitor_rect: dict, windows: list) -> list[tuple[str, str]]:
    """(app_name, window_title) of every window showing on the monitor, not just the
    largest, so a small window in front of a big one is seen too. On Windows and Linux
    only the foreground window is known (see get_windows_snapshot)."""
    if platform.system() != "Darwin":
        app_name, title = _foreground_app_for_monitor(monitor_rect, windows)
        return [(app_name, title)] if app_name else []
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


def get_app_for_monitor(monitor_rect: dict, windows: list) -> tuple[str, str]:
    """Return (app_name, window_title) of the dominant window on the given monitor.

    Iterates the pre-fetched window snapshot and picks the window with the largest
    overlap area with `monitor_rect` (an mss monitor dict with keys left/top/width/height).
    Skips desktop layers (< 0) and overlay/menu-bar layers (> 25).
    kCGWindowName may be None for Electron apps — returns "" for title in that case.
    Falls back to get_active_app() if windows is empty or no overlap is found.
    On Windows and Linux only the foreground window is known: it goes to the monitor
    that contains its centre and every other monitor gets ("", "").
    """
    if platform.system() != "Darwin":
        return _foreground_app_for_monitor(monitor_rect, windows)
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
        if area > best_area:
            best_area = area
            best_app = w.get("kCGWindowOwnerName") or ""
            best_title = w.get("kCGWindowName") or ""

    if best_app:
        return best_app, best_title
    return get_active_app()


def capture_all_monitors_with_rects() -> list[tuple[int, "Image.Image", dict]]:
    """Like capture_all_monitors() but also returns the raw mss monitor dict per monitor.
    Each element: (monitor_index, PIL.Image, mss_monitor_dict).
    The mss_monitor_dict contains left/top/width/height for overlap detection.
    """
    sct = _get_mss()
    results = []
    for idx, monitor in enumerate(sct.monitors[1:], start=1):
        raw = sct.grab(monitor)
        img = Image.frombytes("RGB", raw.size, raw.bgra, "raw", "BGRX")
        results.append((idx, img, dict(monitor)))
    return results


def capture_screenshot() -> Image.Image:
    """Capture the primary monitor and return a PIL Image."""
    sct = _get_mss()
    monitor = sct.monitors[1]  # primary monitor
    raw = sct.grab(monitor)
    return Image.frombytes("RGB", raw.size, raw.bgra, "raw", "BGRX")


def capture_all_monitors() -> list[tuple[int, Image.Image]]:
    """Capture every connected monitor. Returns list of (monitor_index, image).
    monitor_index matches mss.monitors — starts at 1 (monitors[0] is the combined virtual screen).
    """
    sct = _get_mss()
    results = []
    for idx, monitor in enumerate(sct.monitors[1:], start=1):
        raw = sct.grab(monitor)
        img = Image.frombytes("RGB", raw.size, raw.bgra, "raw", "BGRX")
        results.append((idx, img))
    return results


def save_screenshot(image: Image.Image, *, key: bytes | None = None, monitor_index: int = 0) -> Path:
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
