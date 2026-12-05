"""Daemon side of Wayland capture: run the PipeWire helper and keep its latest frames.

The PipeWire code is ctypes over the system ``libpipewire-0.3``, and a mistake there can
segfault, so it runs in a helper process (``pipewire_helper``) started from the same
Python. One helper serves one portal session: one PipeWire connection, one stream per
monitor. This module never loads PipeWire itself; a helper crash only stops capture.

Wire format, helper -> parent, each message: ``HEADER`` = kind, node id, width, height,
payload length, then the payload.
- ``FRAM``: a frame from that node; payload = RGB bytes (width * height * 3).
- ``STAT``: a state change; payload = UTF-8 text ("connecting", "streaming",
  "ended: ..."). Node 0 means the whole helper. After an "ended" state the helper exits.
"""

from __future__ import annotations

import logging
import struct
import subprocess
import sys
import threading
from collections.abc import Callable, Iterable

logger = logging.getLogger(__name__)

HEADER = struct.Struct("<4sIIII")
FRAME, STATE = b"FRAM", b"STAT"
HELPER_MODULE = "brn_daemon.capture_wayland.pipewire_helper"


class PipeWireCapture:
    """Start the helper for some PipeWire nodes and keep the latest frame of each.

    ``fd`` is a PipeWire connection (the portal's ``OpenPipeWireRemote``); None connects
    to the user's default PipeWire, which only tests use. The helper gets its own copy of
    the fd; the caller still owns and closes its own.
    """

    def __init__(self, nodes: Iterable[int], fd: int | None = None, interval: float = 1.0) -> None:
        self.nodes = list(nodes)
        cmd = [sys.executable, "-m", HELPER_MODULE, "--interval", str(interval)]
        for node in self.nodes:
            cmd += ["--node", str(node)]
        if fd is not None:
            cmd += ["--fd", str(fd)]
        self.cond = threading.Condition()
        self.state = "starting"
        self.frames = 0
        self._latest: dict[int, tuple[int, int, bytes]] = {}
        self.proc = subprocess.Popen(
            cmd,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            pass_fds=(fd,) if fd is not None else (),
        )
        self._thread = threading.Thread(target=self._read, name="pipewire-capture", daemon=True)
        self._thread.start()

    def _read(self) -> None:
        stdout = self.proc.stdout
        assert stdout is not None
        while len(head := stdout.read(HEADER.size)) == HEADER.size:
            kind, node, width, height, size = HEADER.unpack(head)
            payload = stdout.read(size)
            if len(payload) != size:
                break
            with self.cond:
                if kind == FRAME and len(payload) == width * height * 3:
                    self._latest[node] = (width, height, payload)
                    self.frames += 1
                elif kind == STATE:
                    text = payload.decode(errors="replace")
                    if node == 0 or text.startswith("ended"):
                        self.state = text
                    logger.info("PipeWire capture: node %s %s", node or "-", text)
                self.cond.notify_all()
        code = self.proc.wait()
        with self.cond:
            if not self.stopped:
                self.state = f"crashed: helper exit code {code}" if code else "ended: helper exited"
                logger.warning("PipeWire capture: %s", self.state)
            self.cond.notify_all()

    @property
    def stopped(self) -> bool:
        return self.state.startswith(("ended", "crashed"))

    def get_frame(self, node: int) -> tuple[int, int, bytes] | None:
        """(width, height, RGB bytes) of the node's latest frame; None before the first one
        or once capture has stopped, so a stopped stream never yields a stale frame."""
        with self.cond:
            return None if self.stopped else self._latest.get(node)

    def wait_for(self, predicate: Callable[[], bool], timeout: float) -> bool:
        with self.cond:
            return self.cond.wait_for(predicate, timeout)

    def close(self) -> None:
        """Stop the helper (SIGTERM, then SIGKILL after 5 s) and wait for its reader."""
        if self.proc.poll() is None:
            self.proc.terminate()
            try:
                self.proc.wait(5)
            except subprocess.TimeoutExpired:
                self.proc.kill()
        self._thread.join(5)
