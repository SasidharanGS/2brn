"""Stand-in for brn_daemon.capture_wayland.pipewire_helper in the daemon-side tests.

Speaks the same stdout protocol. FAKE_PW_MODE picks the behaviour:
    frames  a state and one frame per node, then wait for SIGTERM and say "stopped"
    crash   one frame per node, then abort (no "ended" state)
    ended   one frame per node, then "ended: source removed" and exit 0
    torn    half a message, then exit 0
"""

import argparse
import os
import signal
import sys
import threading

from brn_daemon.capture_wayland.pipewire_capture import FRAME, HEADER, STATE


def send(kind, node, payload, w=0, h=0):
    sys.stdout.buffer.write(HEADER.pack(kind, node, w, h, len(payload)) + payload)
    sys.stdout.buffer.flush()


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--node", type=int, action="append", required=True)
    ap.add_argument("--interval", type=float)
    args = ap.parse_args()
    mode = os.environ["FAKE_PW_MODE"]
    stop = threading.Event()
    signal.signal(signal.SIGTERM, lambda *_: stop.set())
    if mode == "torn":
        sys.stdout.buffer.write(HEADER.pack(FRAME, 1, 2, 2, 12) + b"\1\2")
        return
    for i, node in enumerate(args.node):
        send(STATE, node, b"streaming")
        w, h = 2 + i, 1
        send(FRAME, node, bytes([node % 256]) * (w * h * 3), w, h)
    if mode == "crash":
        os.abort()
    if mode == "ended":
        send(STATE, 0, b"ended: source removed (node 7)")
        return
    while not stop.wait(0.1):
        pass
    send(STATE, 0, b"ended: stopped")


if __name__ == "__main__":
    main()
