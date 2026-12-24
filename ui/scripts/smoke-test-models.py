"""Run by smoke-test.mjs with the packaged app's Python: one OCR call and one search
embedding, through the daemon's own code."""

import asyncio
import math
import os

from brn_daemon.ocr import extract_text
from brn_daemon.search_model import SearchModel
from PIL import Image, ImageDraw, ImageFont

# RapidOCR downloads a model that isn't in the package, which would hide that it's missing.
os.environ["HTTPS_PROXY"] = "http://127.0.0.1:9"  # nothing answers there

image = Image.new("RGB", (640, 120), "white")
ImageDraw.Draw(image).text((20, 30), "Hello World", fill="black", font=ImageFont.load_default(size=48))
text = extract_text(image)
assert "Hello" in text and "World" in text, f"OCR read {text!r}"
print("OK: OCR read the test image")

vector = asyncio.run(SearchModel().embed("Hello World"))
assert math.isclose(math.hypot(*vector), 1, abs_tol=1e-3), "the search vector is not a unit vector"
print(f"OK: the search model returned a vector of {len(vector)} numbers")
