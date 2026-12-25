import sys
from types import SimpleNamespace

import pytest
from PIL import Image
import numpy as np


def _make_mock_screenshot(color=(100, 100, 100)):
    arr = np.full((200, 300, 3), color, dtype=np.uint8)
    return Image.fromarray(arr)


def test_get_active_app_returns_string():
    from brn_daemon.capture import get_active_app

    app_name, window_title = get_active_app()
    assert isinstance(app_name, str)
    assert isinstance(window_title, str)


def test_save_screenshot_creates_file(tmp_home):
    from brn_daemon.capture import save_screenshot
    from brn_daemon.db import get_brn_home

    img = _make_mock_screenshot()
    path = save_screenshot(img)
    assert path.exists()
    assert path.suffix == ".jpg"
    assert str(get_brn_home()) in str(path)


def test_save_screenshot_nested_by_date(tmp_home):
    from brn_daemon.capture import save_screenshot

    img = _make_mock_screenshot()
    path = save_screenshot(img)
    # path format: ~/.2brn/screenshots/YYYY/MM/DD/<timestamp>.jpg
    # check that there are at least 4 path components after screenshots/
    parts = path.parts
    screenshots_idx = next(i for i, p in enumerate(parts) if p == "screenshots")
    date_parts = parts[screenshots_idx + 1 :]
    assert len(date_parts) >= 4  # YYYY / MM / DD / filename.jpg


# ── Per-monitor app detection tests ──────────────────────────────────────────


@pytest.mark.skipif(
    sys.platform.startswith("linux"), reason="CI's Linux has no display: see test_active_window.py"
)
def test_get_windows_snapshot_returns_list():
    from brn_daemon.capture import get_windows_snapshot

    result = get_windows_snapshot()
    assert isinstance(result, list)


def test_get_app_for_monitor_no_windows_falls_back():
    """Empty windows list → falls back to get_active_app(), returns strings."""
    from brn_daemon.capture import get_app_for_monitor

    monitor = {"left": 0, "top": 0, "width": 1920, "height": 1080}
    app_name, window_title = get_app_for_monitor(monitor, [])
    assert isinstance(app_name, str)
    assert isinstance(window_title, str)


def _make_window(owner: str, title: str, x: int, y: int, w: int, h: int, layer: int = 0) -> dict:
    return {
        "kCGWindowOwnerName": owner,
        "kCGWindowName": title,
        "kCGWindowLayer": layer,
        "kCGWindowBounds": {"X": float(x), "Y": float(y), "Width": float(w), "Height": float(h)},
    }


@pytest.mark.skipif(sys.platform != "darwin", reason="kCGWindow keys are macOS-only")
def test_get_app_for_monitor_picks_largest_overlap():
    """Window with larger overlap area should win."""
    from brn_daemon.capture import get_app_for_monitor

    monitor = {"left": 0, "top": 0, "width": 1920, "height": 1080}
    small_win = _make_window("Small", "Small Window", 0, 0, 100, 100)  # 100×100 = 10 000 px²
    large_win = _make_window(
        "Large", "Large Window", 0, 0, 1920, 1080
    )  # fills monitor = 2 073 600 px²
    app_name, window_title = get_app_for_monitor(monitor, [small_win, large_win])
    assert app_name == "Large"
    assert window_title == "Large Window"


@pytest.mark.skipif(sys.platform != "darwin", reason="kCGWindow keys are macOS-only")
def test_get_app_for_monitor_skips_negative_layers(monkeypatch):
    """Windows with layer < 0 (desktop/Finder) must be skipped."""
    from brn_daemon import capture

    # The fallback asks the OS for the frontmost app, which on a macOS CI runner
    # really is Finder; stand it in so only the skipping is tested.
    monkeypatch.setattr(capture, "get_active_app", lambda: ("Fallback", ""))
    monitor = {"left": 0, "top": 0, "width": 1920, "height": 1080}
    desktop_win = _make_window("Finder", "Desktop", 0, 0, 1920, 1080, layer=-2147483630)
    # Only the desktop window exists — should fall back, not return "Finder"
    app_name, _ = capture.get_app_for_monitor(monitor, [desktop_win])
    assert app_name == "Fallback"


@pytest.mark.skipif(sys.platform != "darwin", reason="kCGWindow keys are macOS-only")
def test_get_app_for_monitor_skips_high_layers():
    """Windows with layer > 25 (menu bar, overlays) must be skipped."""
    from brn_daemon.capture import get_app_for_monitor

    monitor = {"left": 0, "top": 0, "width": 1920, "height": 1080}
    overlay_win = _make_window("SystemUIServer", "Menu Bar", 0, 0, 1920, 30, layer=25)
    high_win = _make_window("SystemUIServer", "Overlay", 0, 0, 1920, 30, layer=26)
    # layer=25 is allowed (boundary), layer=26 is skipped
    app_name_25, _ = get_app_for_monitor(monitor, [overlay_win])
    assert app_name_25 == "SystemUIServer"
    app_name_26, _ = get_app_for_monitor(monitor, [high_win])
    assert app_name_26 != "SystemUIServer"


def test_save_screenshot_encrypted_writes_enc_file(tmp_home):
    """When a key is passed, the file is written with a .jpg.enc suffix and the bytes round-trip."""
    from brn_daemon.capture import save_screenshot
    from brn_daemon.encryption import ENCRYPTED_EXT, decrypt_bytes, derive_key, SALT_LENGTH

    key = derive_key("test-password-1234", b"\x11" * SALT_LENGTH)
    img = _make_mock_screenshot(color=(50, 100, 150))
    path = save_screenshot(img, key=key)
    assert path.exists()
    assert str(path).endswith(ENCRYPTED_EXT)

    # Decrypt and verify it's a valid JPEG (starts with JPEG SOI marker 0xFFD8)
    pt = decrypt_bytes(path.read_bytes(), key)
    assert pt[:2] == b"\xff\xd8"


def test_each_grab_covers_the_displays_connected_right_now(monkeypatch):
    """A display plugged in later is captured, an unplugged one isn't (#248)."""
    from brn_daemon import capture

    built_in = {"left": 0, "top": 0, "width": 4, "height": 2}
    external = {"left": 4, "top": 0, "width": 6, "height": 3}
    connected = [built_in]
    open_grabbers = []

    class FakeMSS:
        """Like mss.MSS: reads the list of displays once, and works only until closed."""

        def __init__(self):
            self.monitors = [{"left": 0, "top": 0, "width": 10, "height": 3}, *connected]
            open_grabbers.append(self)

        def __enter__(self):
            return self

        def __exit__(self, *exc):
            open_grabbers.remove(self)

        def grab(self, monitor):
            assert self in open_grabbers
            size = (monitor["width"], monitor["height"])
            return SimpleNamespace(size=size, bgra=b"\x01\x02\x03\x00" * (size[0] * size[1]))

    monkeypatch.setattr(capture, "is_wayland_session", lambda: False)
    monkeypatch.setattr(capture.mss, "MSS", FakeMSS)

    def grabbed():
        grabs = capture.capture_all_monitors_with_rects()
        for _, image, rect in grabs:
            assert image.size == (rect["width"], rect["height"])
            assert image.getpixel((0, 0)) == (3, 2, 1)  # BGRX to RGB
        return [(index, rect) for index, _, rect in grabs]

    assert grabbed() == [(1, built_in)]
    connected.append(external)
    assert grabbed() == [(1, built_in), (2, external)]
    connected.remove(built_in)
    assert grabbed() == [(1, external)]
    assert open_grabbers == []


# ── windows_on_monitor: every visible window, not only the largest ──────────


@pytest.fixture
def on_mac(monkeypatch):
    from brn_daemon import capture

    monkeypatch.setattr(capture.platform, "system", lambda: "Darwin")


def test_windows_on_monitor_includes_a_small_window_in_front(on_mac):
    from brn_daemon.capture import windows_on_monitor

    monitor = {"left": 0, "top": 0, "width": 1920, "height": 1080}
    editor = _make_window("Code", "main.py", 0, 0, 1920, 1080)
    vault = _make_window("1Password", "Vault", 700, 300, 400, 300)
    assert windows_on_monitor(monitor, [vault, editor]) == [
        ("1Password", "Vault"),
        ("Code", "main.py"),
    ]


def test_windows_on_monitor_skips_the_menu_bar_desktop_and_invisible_windows(on_mac):
    from brn_daemon.capture import windows_on_monitor

    monitor = {"left": 0, "top": 0, "width": 1920, "height": 1080}
    status_item = _make_window("1Password", "", 1800, 0, 30, 24, layer=25)
    desktop = _make_window("Finder", "Desktop", 0, 0, 1920, 1080, layer=-2147483630)
    helper = _make_window("Helper", "", 10, 10, 1, 1)
    transparent = {**_make_window("Ghost", "", 0, 0, 500, 500), "kCGWindowAlpha": 0}
    elsewhere = _make_window("Mail", "Inbox", 2000, 0, 800, 600)  # on another monitor
    assert windows_on_monitor(monitor, [status_item, desktop, helper, transparent, elsewhere]) == []


@pytest.mark.skipif(sys.platform != "darwin", reason="kCGWindow keys are macOS-only")
def test_macos_overlays_do_not_name_the_capture(monkeypatch):
    """Notification Center can keep an invisible window over the whole screen (#441)."""
    from types import SimpleNamespace

    import AppKit

    from brn_daemon.capture import get_app_for_monitor

    bundles = {7: "com.apple.notificationcenterui", 8: "com.example.editor"}
    monkeypatch.setattr(
        AppKit,
        "NSRunningApplication",
        SimpleNamespace(
            runningApplicationWithProcessIdentifier_=lambda pid: SimpleNamespace(
                bundleIdentifier=lambda: bundles[pid]
            )
        ),
    )
    overlay = _make_window("Centro de notificaciones", "", 0, 0, 1920, 1080, layer=21)
    editor = _make_window("Editor", "notes", 0, 40, 1800, 1000)
    windows = [{**overlay, "kCGWindowOwnerPID": 7}, {**editor, "kCGWindowOwnerPID": 8}]
    monitor = {"left": 0, "top": 0, "width": 1920, "height": 1080}
    assert get_app_for_monitor(monitor, windows) == ("Editor", "notes")
