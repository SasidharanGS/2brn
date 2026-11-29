"""2brn makes no network calls except to the user's AI provider."""

import os
import subprocess
import sys


def test_litellm_uses_its_bundled_model_list():
    import brn_daemon  # noqa: F401

    assert os.environ.get("LITELLM_LOCAL_MODEL_COST_MAP") == "True"


def test_importing_the_daemon_does_not_fetch_litellm_model_list():
    # Fresh interpreter, so LiteLLM's import-time fetch would actually run. Any
    # attempt to open a connection fails the check.
    code = """
import socket
def refuse(*args, **kwargs):
    raise SystemExit("network call at import: %r" % (args,))
socket.socket.connect = refuse
socket.create_connection = refuse
import brn_daemon.llm  # imports litellm
"""
    env = {k: v for k, v in os.environ.items() if k != "LITELLM_LOCAL_MODEL_COST_MAP"}
    result = subprocess.run([sys.executable, "-c", code], env=env, capture_output=True, text=True, timeout=300)
    assert result.returncode == 0, result.stderr[-2000:]
