"""Wayland capture for the capture loop: a portal session plus its PipeWire reader.

``start()`` opens the portal session in a background thread (the first time, the user
answers a "share your screen" prompt meanwhile) and then starts the PipeWire helper.
``grab()`` returns the latest frame of every monitor, or raises CaptureUnavailable with
the reason when there is nothing to capture. After the user cancels, or the session or
its streams end, it stays stopped until ``start()`` runs again (on Resume or the next
daemon start): 2brn never re-prompts on its own.
"""

from __future__ import annotations

import logging
import threading
from pathlib import Path

from PIL import Image

from brn_daemon.capture import CaptureUnavailable
from brn_daemon.capture_wayland import portal
from brn_daemon.capture_wayland.pipewire_capture import PipeWireCapture

logger = logging.getLogger(__name__)

SCREENCAST_PENDING = "screencast_pending"  # the portal session is starting (maybe a prompt)


class WaylandCapture:
    def __init__(self, token_path: Path | None = None) -> None:
        self.token_path = token_path
        self._lock = threading.Lock()
        self._reason: str | None = portal.SCREENCAST_STOPPED  # None while running
        self._starting = False
        self._session: portal.ScreenCastSession | None = None
        self._capture: PipeWireCapture | None = None
        self._monitors: list[tuple[int, dict]] = []  # (node id, logical rect), stream order

    def start(self) -> None:
        """Start a portal session unless one is running or starting."""
        with self._lock:
            if self._starting or self._reason is None:
                return
            self._starting, self._reason = True, SCREENCAST_PENDING
            self._session = portal.ScreenCastSession(self.token_path)
        threading.Thread(
            target=self._run, args=(self._session,), name="screencast-start", daemon=True
        ).start()

    def _run(self, session: portal.ScreenCastSession) -> None:
        try:
            streams = session.start()
            capture = PipeWireCapture([s.node_id for s in streams], fd=session.fd)
        except portal.PortalError as exc:
            logger.warning("Screen recording on Wayland didn't start: %s (%s)", exc, exc.reason)
            with self._lock:
                self._starting, self._reason = False, exc.reason
                if self._session is session:
                    self._session = None
            return
        except Exception:  # the helper couldn't be started: stop, the safe side
            logger.exception("Screen recording on Wayland didn't start")
            session.close()
            with self._lock:
                self._starting, self._reason = False, portal.SCREENCAST_STOPPED
                if self._session is session:
                    self._session = None
            return
        with self._lock:
            self._starting = False
            if self._session is not session:  # closed meanwhile
                capture.close()
                session.close()
                return
            self._capture = capture
            self._monitors = list(
                zip((s.node_id for s in streams), portal.monitor_rects(streams), strict=True)
            )
            self._reason = None

    def grab(self) -> list[tuple[int, Image.Image, dict]]:
        """(monitor index, image, logical rect) per monitor that has a frame. Raises
        CaptureUnavailable when the session isn't running."""
        with self._lock:
            reason, session, capture, monitors = (
                self._reason,
                self._session,
                self._capture,
                self._monitors,
            )
        if reason is not None or session is None or capture is None:
            raise CaptureUnavailable(reason or portal.SCREENCAST_STOPPED)
        if session.closed.is_set() or capture.stopped:
            why = session.closed_reason if session.closed.is_set() else capture.state
            logger.warning("Screen recording on Wayland stopped: %s", why)
            self._stop(portal.SCREENCAST_STOPPED)
            raise CaptureUnavailable(portal.SCREENCAST_STOPPED)
        grabs = []
        for index, (node, rect) in enumerate(monitors, start=1):
            frame = capture.get_frame(node)
            if frame is None:  # nothing from this monitor yet: skip it this tick
                continue
            width, height, rgb = frame
            grabs.append((index, Image.frombytes("RGB", (width, height), rgb), dict(rect)))
        return grabs

    def close(self) -> None:
        """Stop for good (daemon shutdown)."""
        self._stop(portal.SCREENCAST_STOPPED)

    def _stop(self, reason: str) -> None:
        with self._lock:
            session, capture = self._session, self._capture
            self._session, self._capture, self._monitors = None, None, []
            self._reason = reason
        if capture:
            capture.close()
        if session:
            session.close()
