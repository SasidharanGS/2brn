"""The daemon works without the dependencies the lock excludes (pyproject.toml
[tool.uv] exclude-dependencies, #348). If an upstream release starts importing one of
them on a path 2brn uses, this fails here instead of in the packaged app."""

import subprocess
import sys

EXCLUDED = ("scipy", "sympy", "mpmath", "kubernetes")

CODE = """
import asyncio, importlib.abc, sys, tempfile
EXCLUDED = tuple(sys.argv[1:])
class Block(importlib.abc.MetaPathFinder):
    def find_spec(self, name, path, target=None):
        if name.split(".")[0] in EXCLUDED:
            raise ImportError("excluded dependency imported: " + name)
sys.meta_path.insert(0, Block())

from PIL import Image
import brn_daemon.main  # builds the app (imports every route, LiteLLM, chromadb)
from brn_daemon import dedup, embeddings, ocr, search_model

img = Image.new("RGB", (64, 64), "white")
assert dedup.is_duplicate(dedup.compute_phash(img), dedup.compute_phash(img))
ocr._engine()  # loads the onnxruntime OCR models
store = embeddings.ChromaStore(tempfile.mkdtemp())
vector = asyncio.run(search_model.SearchModel().embed("hi"))  # the bundled search model
asyncio.run(store.add("a", "hi", {"k": 1}, vector))
assert asyncio.run(store.query(vector, 1))["documents"] == [["hi"]]
loaded = [m for m in sys.modules if m.split(".")[0] in EXCLUDED]
assert not loaded, loaded
"""


def test_daemon_runs_without_excluded_dependencies():
    result = subprocess.run([sys.executable, "-c", CODE, *EXCLUDED], capture_output=True, text=True, timeout=300)
    assert result.returncode == 0, result.stderr[-3000:]
