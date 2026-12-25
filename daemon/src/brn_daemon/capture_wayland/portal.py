"""The ScreenCast portal client: ask once to record every monitor, get PipeWire streams.

On Wayland an app can't read the screen itself. It asks the desktop through
``org.freedesktop.portal.ScreenCast`` (xdg-desktop-portal), which shows a "share your
screen" prompt and hands back one PipeWire stream per monitor plus a PipeWire fd:
https://flatpak.github.io/xdg-desktop-portal/docs/doc-org.freedesktop.portal.ScreenCast.html

Flow: CreateSession -> SelectSources (monitors, several, persist_mode 2) -> Start (the
prompt) -> OpenPipeWireRemote (the fd). The first three answer through a Request
object's ``Response`` signal, so we subscribe to it on the predicted request path
before each call:
https://flatpak.github.io/xdg-desktop-portal/docs/doc-org.freedesktop.portal.Request.html

With persist_mode 2, Start returns a restore token. Passing it to the next
SelectSources restores the same choice without a prompt. A token is single use, so the
new one from every Start replaces the stored one at once.

Uses jeepney's threaded router (jeepney is a Linux-only dependency, imported lazily) so
the session's ``Closed`` signal can be watched while other calls go out.
"""

from __future__ import annotations

import contextlib
import logging
import os
import queue
import secrets
import tempfile
import threading
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from brn_daemon.db import get_brn_home

logger = logging.getLogger(__name__)

# Why there is no capture, as /status reports it (capture.CaptureUnavailable reasons).
SCREENCAST_UNAVAILABLE = "screencast_unavailable"  # no portal, or it failed
SCREENCAST_CANCELLED = "screencast_cancelled"  # the user said no to the prompt
SCREENCAST_STOPPED = "screencast_stopped"  # the session or its streams ended

TOKEN_FILE = "screencast_restore_token"

_BUS_NAME = "org.freedesktop.portal.Desktop"
_OBJECT_PATH = "/org/freedesktop/portal/desktop"
_SCREENCAST = "org.freedesktop.portal.ScreenCast"
_REQUEST = "org.freedesktop.portal.Request"
_SESSION = "org.freedesktop.portal.Session"

SOURCE_MONITOR = 1
PERSIST_UNTIL_REVOKED = 2
_PERSIST_SINCE_VERSION = 4  # restore tokens came with ScreenCast version 4
RESPONSE_OK, RESPONSE_CANCELLED = 0, 1  # 2: the request ended some other way

_CALL_TIMEOUT = 30.0  # a method reply, or a Response that needs no user action

# A rect containing every window: used when the portal doesn't say where a stream is.
WHOLE_DESKTOP = {"left": -(1 << 20), "top": -(1 << 20), "width": 1 << 21, "height": 1 << 21}


class PortalError(Exception):
    """Screen recording through the portal failed. ``reason`` is one of the SCREENCAST_*
    constants; the message says what happened, for the log."""

    def __init__(self, reason: str, detail: str):
        super().__init__(detail)
        self.reason = reason


@dataclass(frozen=True)
class Stream:
    """One PipeWire stream from Start. Position and size are in the compositor's logical
    coordinates (the same space as window rects); either can be missing."""

    node_id: int
    position: tuple[int, int] | None = None
    size: tuple[int, int] | None = None


def monitor_rects(streams: list[Stream]) -> list[dict]:
    """The monitor rect (left/top/width/height, logical) of each stream, in stream order.

    If any stream lacks a position or size (KDE's "full workspace", say), every stream
    covers the whole desktop: exclusions then apply to every window, the safe side.
    """
    if any(s.position is None or s.size is None for s in streams):
        return [dict(WHOLE_DESKTOP) for _ in streams]
    rects = []
    for s in streams:
        assert s.position and s.size
        (left, top), (width, height) = s.position, s.size
        rects.append({"left": left, "top": top, "width": width, "height": height})
    return rects


def request_path(unique_name: str, token: str) -> str:
    """Where the portal puts the Request for a call made with ``handle_token``: the
    caller's unique name without ':' and with '.' as '_'."""
    sender = unique_name.lstrip(":").replace(".", "_")
    return f"{_OBJECT_PATH}/request/{sender}/{token}"


# --- Restore token -------------------------------------------------------------------------


def default_token_path() -> Path:
    return get_brn_home() / TOKEN_FILE


def load_restore_token(path: Path) -> str | None:
    try:
        return path.read_text(encoding="utf-8").strip() or None
    except OSError:
        return None


def save_restore_token(path: Path, token: str) -> None:
    """Write the token atomically, readable only by the user (0600)."""
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=f".{path.name}.", suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:  # mkstemp creates it 0600
            f.write(token)
        os.replace(tmp, path)
    except BaseException:
        with contextlib.suppress(OSError):
            os.unlink(tmp)
        raise


def delete_restore_token(path: Path) -> None:
    path.unlink(missing_ok=True)


# --- The session ----------------------------------------------------------------------------


def _variant_value(options: dict, key: str) -> Any:
    """The value of a{sv} entry ``key`` (jeepney gives variants as (signature, value))."""
    entry = options.get(key)
    return entry[1] if entry else None


def _parse_streams(results: dict) -> list[Stream]:
    streams = []
    for node_id, props in _variant_value(results, "streams") or []:
        position, size = _variant_value(props, "position"), _variant_value(props, "size")
        streams.append(
            Stream(
                int(node_id),
                tuple(position) if position else None,  # type: ignore[arg-type]
                tuple(size) if size else None,
            )
        )  # type: ignore[arg-type]
    return streams


class ScreenCastSession:
    """One portal session recording every monitor.

    ``start()`` blocks until the session runs (the first time, until the user answers
    the prompt) and raises PortalError when it can't. Then ``streams`` and ``fd`` (the
    PipeWire connection; this object owns it) are set, and ``closed`` is set once the
    portal ends the session ("Stop sharing", a monitor unplugged) or ``close()`` runs.
    """

    def __init__(self, token_path: Path | None = None, bus: str = "SESSION") -> None:
        self.token_path = token_path or default_token_path()
        self.bus = bus
        self.streams: list[Stream] = []
        self.fd: int | None = None
        self.closed = threading.Event()
        self.closed_reason = ""
        self._closing = threading.Event()
        self._conn: Any = None
        self._router: Any = None
        self._session: str | None = None
        self._closed_filter: Any = None

    # Public

    def start(self) -> list[Stream]:
        try:
            self._start()
        except PortalError:
            self.close()
            raise
        except Exception as exc:  # no session bus, no portal, a D-Bus error or timeout
            reason = SCREENCAST_STOPPED if self._closing.is_set() else SCREENCAST_UNAVAILABLE
            self.close()
            raise PortalError(reason, f"{type(exc).__name__}: {exc}") from exc
        return self.streams

    def close(self) -> None:
        """End the session and release the fd and the D-Bus connection. Safe to repeat."""
        self._closing.set()
        if self._session and self._router:
            with contextlib.suppress(Exception):
                self._router.send(self._message(self._session, _SESSION, "Close"))
        self._session = None
        if self.fd is not None:
            with contextlib.suppress(OSError):
                os.close(self.fd)
            self.fd = None
        if self._router:
            with contextlib.suppress(Exception):
                self._router.close()
        if self._conn:
            with contextlib.suppress(Exception):
                self._conn.close()
        self._router = self._conn = None
        if not self.closed.is_set():
            self.closed_reason = self.closed_reason or "closed by 2brn"
            self.closed.set()

    # The flow

    def _start(self) -> None:
        from jeepney.io.threading import (  # pyright: ignore[reportMissingImports]
            DBusRouter,
            open_dbus_connection,
        )

        self._conn = open_dbus_connection(bus=self.bus, enable_fds=True)
        self._router = DBusRouter(self._conn)
        version = self._version()

        code, results = self._request(
            "CreateSession",
            "a{sv}",
            (),
            {
                "session_handle_token": ("s", "brn" + secrets.token_hex(8)),
            },
        )
        if code != RESPONSE_OK:
            raise PortalError(SCREENCAST_UNAVAILABLE, f"CreateSession failed (response {code})")
        self._session = str(_variant_value(results, "session_handle"))
        self._closed_filter = self._subscribe(self._session, _SESSION, "Closed")

        token = load_restore_token(self.token_path) if version >= _PERSIST_SINCE_VERSION else None
        options: dict[str, tuple[str, Any]] = {
            "types": ("u", SOURCE_MONITOR),
            "multiple": ("b", True),
        }
        if version >= _PERSIST_SINCE_VERSION:
            options["persist_mode"] = ("u", PERSIST_UNTIL_REVOKED)
        if token:
            options["restore_token"] = ("s", token)
        code, _ = self._request("SelectSources", "oa{sv}", (self._session,), options)
        if code != RESPONSE_OK:
            if token:
                delete_restore_token(self.token_path)
            raise self._refused("SelectSources", code)

        code, results = self._request("Start", "osa{sv}", (self._session, ""), {}, timeout=None)
        if code != RESPONSE_OK:
            raise self._refused("Start", code)
        new_token = _variant_value(results, "restore_token")
        if new_token:
            save_restore_token(self.token_path, str(new_token))
        else:
            delete_restore_token(self.token_path)
        self.streams = _parse_streams(results)
        if not self.streams:
            raise PortalError(SCREENCAST_UNAVAILABLE, "the portal shared no screens")

        reply = self._call(
            self._message(
                _OBJECT_PATH, _SCREENCAST, "OpenPipeWireRemote", "oa{sv}", (self._session, {})
            )
        )
        self.fd = reply.body[0].to_raw_fd()
        logger.info(
            "Screen recording started through the portal: %d stream(s)%s",
            len(self.streams),
            " (restored)" if token else "",
        )
        threading.Thread(target=self._watch_closed, name="screencast-closed", daemon=True).start()

    def _version(self) -> int:
        from jeepney import Properties  # pyright: ignore[reportMissingImports]

        portal = self._address(_OBJECT_PATH, _SCREENCAST)
        return int(self._call(Properties(portal).get("version")).body[0][1])

    @staticmethod
    def _refused(method: str, code: int) -> PortalError:
        if code == RESPONSE_CANCELLED:
            return PortalError(SCREENCAST_CANCELLED, f"{method}: the user cancelled")
        return PortalError(SCREENCAST_UNAVAILABLE, f"{method} failed (response {code})")

    def _watch_closed(self) -> None:
        q = self._closed_filter.queue
        while not self._closing.is_set():
            try:
                q.get(timeout=1)
            except queue.Empty:
                continue
            self.closed_reason = "the desktop ended screen sharing"
            logger.info("Screen recording stopped: %s", self.closed_reason)
            self.closed.set()
            return

    # D-Bus plumbing

    @staticmethod
    def _address(path: str, interface: str) -> Any:
        from jeepney import DBusAddress  # pyright: ignore[reportMissingImports]

        return DBusAddress(path, bus_name=_BUS_NAME, interface=interface)

    def _message(
        self, path: str, interface: str, method: str, signature: str | None = None, body: tuple = ()
    ) -> Any:
        from jeepney import new_method_call  # pyright: ignore[reportMissingImports]

        return new_method_call(self._address(path, interface), method, signature, body)

    def _call(self, message: Any) -> Any:
        """Send a method call, wait for its reply; raises DBusErrorResponse on an error."""
        from jeepney.wrappers import unwrap_msg  # pyright: ignore[reportMissingImports]

        reply = self._router.send_and_get_reply(message, timeout=_CALL_TIMEOUT)
        unwrap_msg(reply)
        return reply

    def _subscribe(self, path: str, interface: str, member: str) -> Any:
        """Start delivering a signal to a filter queue (the handle's ``.queue``)."""
        from jeepney import MatchRule, message_bus  # pyright: ignore[reportMissingImports]
        from jeepney.io.threading import Proxy  # pyright: ignore[reportMissingImports]

        rule = MatchRule(type="signal", interface=interface, member=member, path=path)
        handle = self._router.filter(rule, bufsize=4)
        Proxy(message_bus, self._router, timeout=_CALL_TIMEOUT).AddMatch(rule)
        return handle

    def _request(
        self,
        method: str,
        signature: str,
        args: tuple,
        options: dict,
        timeout: float | None = _CALL_TIMEOUT,
    ) -> tuple[int, dict]:
        """Call a portal method that answers through a Request; return (code, results).
        ``timeout=None`` waits as long as the user takes (until ``close()``)."""
        token = "brn" + secrets.token_hex(8)
        handle = self._subscribe(
            request_path(self._router.unique_name, token), _REQUEST, "Response"
        )
        try:
            body = (*args, {**options, "handle_token": ("s", token)})
            self._call(self._message(_OBJECT_PATH, _SCREENCAST, method, signature, body))
            deadline = None if timeout is None else time.monotonic() + timeout
            while True:
                if self._closing.is_set():
                    raise PortalError(SCREENCAST_STOPPED, f"{method}: closed while waiting")
                if deadline is not None and time.monotonic() > deadline:
                    raise PortalError(SCREENCAST_UNAVAILABLE, f"{method}: no response")
                try:
                    response = handle.queue.get(timeout=0.5)
                except queue.Empty:
                    continue
                code, results = response.body
                return int(code), results
        finally:
            handle.close()
