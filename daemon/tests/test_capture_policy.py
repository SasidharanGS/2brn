"""CapturePolicy: per-tick keep/skip decisions.

Hashes are synthetic hex strings (is_duplicate works on hamming distance), so
every test is deterministic and independent of image content. 64-bit hashes at
threshold 0.95 tolerate at most 3 differing bits.
"""

from dataclasses import replace

import pytest
from PIL import Image

from brn_daemon.capture_policy import CapturePolicy, Frame, is_private_browser_window

_IMG = Image.new("RGB", (8, 8), color=0)

HASH_ZERO = "0" * 16  # baseline
HASH_NEAR = "0" * 15 + "1"  # 1 bit off  → similarity 63/64 ≈ 0.98 → duplicate
HASH_FAR = "f" * 16  # 64 bits off → similarity 0      → change


def _frame(monitor_idx: int = 1) -> Frame:
    return Frame(
        monitor_index=monitor_idx,
        image=_IMG,
        monitor_rect={"left": 0, "top": 0},
        app_name="Code",
        window_title="window",
    )


def _policy(**overrides) -> CapturePolicy:
    kwargs = {"heartbeat_seconds": 60.0, "change_cooldown_seconds": 5.0, **overrides}
    return CapturePolicy(**kwargs)


def _bits(n: int) -> str:
    """A 64-bit hash with the n lowest bits set — n hamming steps from HASH_ZERO."""
    return f"{(1 << n) - 1:016x}"


# ── change trigger ───────────────────────────────────────────────────────────


def test_first_frame_ever_is_kept_as_change():
    kept = _policy().select([_frame()], [HASH_ZERO], now=0.0)
    assert len(kept) == 1
    assert kept[0].trigger == "change"
    assert kept[0].unchanged is False


def test_unchanged_frame_is_skipped():
    policy = _policy()
    policy.select([_frame()], [HASH_ZERO], now=0.0)
    assert policy.select([_frame()], [HASH_NEAR], now=10.0) == []


def test_changed_frame_is_kept_with_change_trigger():
    policy = _policy()
    policy.select([_frame()], [HASH_ZERO], now=0.0)
    kept = policy.select([_frame()], [HASH_FAR], now=10.0)
    assert len(kept) == 1
    assert kept[0].trigger == "change"
    assert kept[0].phash == HASH_FAR


def test_skipped_frames_do_not_become_the_baseline():
    """Slow drift must accumulate against the last *kept* frame until it trips.

    One extra bit per tick: each frame is a duplicate of its predecessor, so a
    baseline that followed every frame would never fire. Against the fixed
    kept-frame baseline, the 4th bit crosses the 0.95 threshold.
    """
    policy = _policy(change_cooldown_seconds=0.0)
    policy.select([_frame()], [HASH_ZERO], now=0.0)
    for tick, n in enumerate((1, 2, 3), start=1):
        assert policy.select([_frame()], [_bits(n)], now=float(tick)) == []
    kept = policy.select([_frame()], [_bits(4)], now=4.0)
    assert len(kept) == 1
    assert kept[0].trigger == "change"


# ── change cooldown ──────────────────────────────────────────────────────────


def test_changes_within_cooldown_are_suppressed():
    policy = _policy(change_cooldown_seconds=5.0)
    policy.select([_frame()], [HASH_ZERO], now=0.0)
    assert policy.select([_frame()], [HASH_FAR], now=1.0) == []
    assert policy.select([_frame()], [HASH_FAR], now=4.9) == []


def test_change_is_kept_once_cooldown_expires():
    policy = _policy(change_cooldown_seconds=5.0)
    policy.select([_frame()], [HASH_ZERO], now=0.0)
    policy.select([_frame()], [HASH_FAR], now=1.0)  # suppressed
    kept = policy.select([_frame()], [HASH_FAR], now=5.0)
    assert len(kept) == 1
    assert kept[0].trigger == "change"


def test_cooldown_is_per_monitor():
    policy = _policy(change_cooldown_seconds=5.0)
    policy.select([_frame(1)], [HASH_ZERO], now=0.0)
    kept = policy.select([_frame(2)], [HASH_ZERO], now=1.0)
    assert [k.frame.monitor_index for k in kept] == [2]


def test_heartbeat_is_not_blocked_by_cooldown():
    policy = _policy(change_cooldown_seconds=120.0)
    policy.select([_frame()], [HASH_ZERO], now=0.0)
    assert policy.select([_frame()], [HASH_FAR], now=30.0) == []  # cooldown
    kept = policy.select([_frame()], [HASH_FAR], now=60.0)
    assert len(kept) == 1
    assert kept[0].trigger == "heartbeat"
    assert kept[0].unchanged is False


# ── heartbeat trigger ────────────────────────────────────────────────────────


def test_heartbeat_keeps_unchanged_frames_and_flags_them():
    policy = _policy()
    policy.select([_frame()], [HASH_ZERO], now=0.0)
    kept = policy.select([_frame()], [HASH_NEAR], now=60.0)
    assert len(kept) == 1
    assert kept[0].trigger == "heartbeat"
    assert kept[0].unchanged is True


def test_no_heartbeat_before_the_interval_elapses():
    policy = _policy()
    policy.select([_frame()], [HASH_ZERO], now=0.0)
    assert policy.select([_frame()], [HASH_NEAR], now=59.0) == []


def test_heartbeat_clock_resets_even_when_no_frames_survive_exclusion():
    """A heartbeat tick with everything excluded still counts as the heartbeat."""
    policy = _policy()
    policy.select([_frame()], [HASH_ZERO], now=100.0)  # first tick: heartbeat
    policy.select([], [], now=161.0)  # heartbeat tick, all excluded
    # 9s after the empty heartbeat: not a heartbeat, unchanged → skipped
    assert policy.select([_frame()], [HASH_NEAR], now=170.0) == []


def test_multi_monitor_selection_is_independent():
    policy = _policy()
    policy.select([_frame(1), _frame(2)], [HASH_ZERO, HASH_ZERO], now=0.0)
    kept = policy.select([_frame(1), _frame(2)], [HASH_NEAR, HASH_FAR], now=10.0)
    assert [k.frame.monitor_index for k in kept] == [2]


# ── adaptive tick pacing ─────────────────────────────────────────────────────


def test_tick_backs_off_exponentially_while_idle():
    policy = _policy()
    policy.select([_frame()], [HASH_ZERO], now=0.0)  # change → 1s
    assert policy.next_tick_seconds(0.0) == 1.0
    policy.select([_frame()], [HASH_NEAR], now=1.0)
    assert policy.next_tick_seconds(1.0) == 2.0
    policy.select([_frame()], [HASH_NEAR], now=3.0)
    assert policy.next_tick_seconds(3.0) == 4.0
    policy.select([_frame()], [HASH_NEAR], now=7.0)
    assert policy.next_tick_seconds(7.0) == 8.0


def test_tick_backoff_caps_at_max_idle():
    policy = _policy()
    policy.select([_frame()], [HASH_ZERO], now=0.0)
    for i in range(10):
        policy.select([_frame()], [HASH_NEAR], now=1.0 + i)
    assert policy.next_tick_seconds(11.0) == 16.0


def test_change_snaps_tick_back_to_min():
    policy = _policy()
    policy.select([_frame()], [HASH_ZERO], now=0.0)
    for i in range(5):
        policy.select([_frame()], [HASH_NEAR], now=1.0 + i)
    assert policy.next_tick_seconds(5.0) > 1.0
    policy.select([_frame()], [HASH_FAR], now=6.0)
    assert policy.next_tick_seconds(6.0) == 1.0


def test_cooldown_suppressed_change_still_resets_tick():
    """A suppressed change means the screen is active — keep sampling fast so
    the post-cooldown keep lands promptly."""
    policy = _policy(change_cooldown_seconds=60.0)
    policy.select([_frame()], [HASH_ZERO], now=0.0)
    policy.select([_frame()], [HASH_NEAR], now=1.0)
    policy.select([_frame()], [HASH_NEAR], now=3.0)
    assert policy.next_tick_seconds(3.0) == 4.0
    assert policy.select([_frame()], [HASH_FAR], now=4.0) == []  # suppressed
    assert policy.next_tick_seconds(4.0) == 1.0


def test_idle_backoff_grows_on_empty_ticks_too():
    """All-excluded ticks are idle ticks: nothing observed, nothing changing."""
    policy = _policy()
    policy.select([], [], now=0.0)
    assert policy.next_tick_seconds(0.0) == 2.0


def test_sleep_never_overshoots_the_next_heartbeat():
    policy = _policy()
    policy.select([_frame()], [HASH_ZERO], now=100.0)  # heartbeat tick
    for i in range(6):
        policy.select([_frame()], [HASH_NEAR], now=101.0 + i)
    # Backed off to 16s, but the next heartbeat is due at t=160.
    assert policy.next_tick_seconds(150.0) == 10.0


def test_sleep_is_at_least_min_tick_even_when_heartbeat_overdue():
    policy = _policy()
    assert policy.next_tick_seconds(1000.0) == 1.0


def test_max_idle_tick_ceiling_is_configurable():
    policy = _policy(max_idle_tick_seconds=4.0)
    policy.select([_frame()], [HASH_ZERO], now=0.0)
    for i in range(5):
        policy.select([_frame()], [HASH_NEAR], now=1.0 + i)
    assert policy.next_tick_seconds(5.0) == 4.0


@pytest.mark.parametrize(
    "app_name,window_title",
    [
        ("Safari", "Private Browsing"),
        ("Firefox", "Example Domain — Private Browsing"),
        ("Firefox", "Firefox — Private Browsing"),
        ("Google Chrome", "New Incognito Tab"),
        ("Brave Browser", "New Private Tab"),
        ("Microsoft Edge", "Example Domain - [InPrivate] - Microsoft Edge"),
        # Windows: exe descriptions, with the browsers' Windows titles
        ("Google Chrome", "New Incognito Tab - Google Chrome"),
        ("Firefox", "Example Domain — Mozilla Firefox Private Browsing"),
        ("Brave Browser", "New Private Tab - Brave"),
        # Linux (X11): WM_CLASS class names
        ("firefox", "Example Domain — Mozilla Firefox Private Browsing"),
        ("Google-chrome", "New Incognito Tab - Google Chrome"),
        ("Brave-browser", "New Private Tab - Brave"),
        ("Microsoft-edge", "Example Domain - [InPrivate] - Microsoft Edge"),
    ],
)
def test_private_browser_windows_are_detected(app_name, window_title):
    assert is_private_browser_window(app_name, window_title)


@pytest.mark.parametrize(
    "app_name,window_title",
    [
        ("Notes", "Private notes"),  # non-browser, "private" in title
        ("Code", "Private Browsing — README.md"),  # marker text, but not a browser
        ("Safari", "Example Domain"),  # normal browser window
        ("Google Chrome", "New Tab"),
        ("Brave Browser", "Private repo · GitHub"),
        ("Microsoft Edge", "Example Domain - Microsoft Edge"),
        ("Firefox", ""),
        ("Google-chrome", "Example Domain - Google Chrome"),
        ("firefox", "Example Domain — Mozilla Firefox"),
        ("code", "Private Browsing — README.md"),  # Linux WM_CLASS of VS Code
        ("", ""),
    ],
)
def test_normal_windows_are_not_flagged_private(app_name, window_title):
    assert not is_private_browser_window(app_name, window_title)


# ── shows_private_window: any window on the monitor counts ───────────────────


def test_a_small_excluded_window_drops_the_frame():
    from brn_daemon.capture_policy import shows_private_window

    windows = [("Code", "main.py"), ("1Password", "Vault")]
    assert shows_private_window(windows, {"1Password"})
    assert not shows_private_window(windows, {"Slack"})


def test_excluded_app_names_match_case_insensitively():
    """Issue #296: an exclusion typed as "vscodium" must still drop "VSCodium"."""
    from brn_daemon.capture_policy import shows_private_window

    assert shows_private_window([("VSCodium", "main.py")], {"vscodium"})
    assert shows_private_window([("1password", "Vault")], {"1Password"})
    assert not shows_private_window([("VSCodium", "main.py")], {"VSCode"})


def test_a_private_browser_window_anywhere_drops_the_frame():
    from brn_daemon.capture_policy import PRIVATE_WINDOW_MARKERS, shows_private_window

    app, marker = next(iter(PRIVATE_WINDOW_MARKERS.items()))
    assert shows_private_window([("Code", "main.py"), (app, f"Bank — {marker}")], set())


# ── a screen that flickers back ──────────────────────────────────────────────


def test_a_screen_that_flickers_back_is_not_kept_again():
    policy = _policy()
    hashes = [HASH_ZERO, HASH_FAR] * 4
    kept = [policy.select([_frame()], [h], now=100.0 + t * 6) for t, h in enumerate(hashes)]
    assert [len(k) for k in kept] == [1, 1, 0, 0, 0, 0, 0, 0]
    assert policy.next_tick_seconds(now=143.0) > 1.0  # and the loop slows down as if idle


def test_the_heartbeat_still_keeps_a_screen_that_flickered_back():
    policy = _policy()
    policy.select([_frame()], [HASH_ZERO], now=100.0)
    policy.select([_frame()], [HASH_FAR], now=110.0)
    kept = policy.select([_frame()], [HASH_ZERO], now=160.0)
    assert [(k.trigger, k.unchanged) for k in kept] == [("heartbeat", False)]


def test_going_back_to_another_window_is_a_change():
    policy = _policy()
    other = replace(_frame(), window_title="other")
    policy.select([_frame()], [HASH_ZERO], now=0.0)
    policy.select([_frame()], [HASH_FAR], now=10.0)
    assert len(policy.select([other], [HASH_ZERO], now=20.0)) == 1
