"""LiteLLM's response models are fully built at import, so threads can't race on it (#335)."""

import os
import subprocess
import sys


def test_daemon_turns_off_deferred_pydantic_builds():
    import brn_daemon  # noqa: F401

    assert os.environ.get("DEFER_PYDANTIC_BUILD") == "false"


def test_litellm_stream_types_have_real_serializers():
    # Fresh interpreter without the variable, so only brn_daemon's own setting counts.
    code = """
import brn_daemon.llm  # imports litellm (and the openai SDK)
from litellm.types.utils import Delta, ModelResponseStream, StreamingChoices
for model in (ModelResponseStream, StreamingChoices, Delta):
    kind = type(model.__pydantic_serializer__).__name__
    assert kind == "SchemaSerializer", f"{model.__name__}: {kind}"
"""
    env = {k: v for k, v in os.environ.items() if k != "DEFER_PYDANTIC_BUILD"}
    result = subprocess.run([sys.executable, "-c", code], env=env, capture_output=True, text=True, timeout=300)
    assert result.returncode == 0, result.stderr[-2000:]
