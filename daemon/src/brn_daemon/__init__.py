import os

# 2brn makes no network calls except to the AI provider the user configures. LiteLLM
# would otherwise download its model price list from GitHub when it's imported; this
# makes it use the copy it ships with. Set here, in the package's __init__, so it's in
# place before any module imports LiteLLM.
os.environ.setdefault("LITELLM_LOCAL_MODEL_COST_MAP", "True")

# The openai SDK, which LiteLLM's response types build on, defers building its
# pydantic models until first use. That lazy build isn't thread-safe, and LiteLLM
# does work in background threads, so a chat stream racing another call could keep
# a half-built model and fail with "'MockValSer' object cannot be converted to
# 'SchemaSerializer'" (#335). Build them at import time instead (no measurable cost).
os.environ.setdefault("DEFER_PYDANTIC_BUILD", "false")
