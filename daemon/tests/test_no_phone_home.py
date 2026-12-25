"""2brn makes no network calls except to the user's AI provider."""

import subprocess
import sys


def test_importing_the_daemon_makes_no_network_calls():
    # Fresh interpreter, so everything the libraries do when imported really happens. Any
    # attempt to open a connection fails the check.
    code = """
import socket
def refuse(*args, **kwargs):
    raise SystemExit("network call at import: %r" % (args,))
socket.socket.connect = refuse
socket.create_connection = refuse
import brn_daemon.main
"""
    result = subprocess.run(
        [sys.executable, "-c", code], capture_output=True, text=True, timeout=300
    )
    assert result.returncode == 0, result.stderr[-2000:]
