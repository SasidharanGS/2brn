import os

# 2brn makes no network calls except to the AI provider the user configures. LiteLLM
# would otherwise download its model price list from GitHub when it's imported; this
# makes it use the copy it ships with. Set here, in the package's __init__, so it's in
# place before any module imports LiteLLM.
os.environ.setdefault("LITELLM_LOCAL_MODEL_COST_MAP", "True")
