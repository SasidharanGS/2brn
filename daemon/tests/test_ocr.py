from unittest.mock import patch

import numpy as np
from PIL import Image, ImageDraw, ImageFont

from brn_daemon.ocr import extract_text, is_text_sparse


def _blank_image() -> Image.Image:
    return Image.fromarray(np.zeros((100, 100, 3), dtype=np.uint8))


def _text_image(text: str, mode: str = "RGB") -> Image.Image:
    img = Image.new("RGB", (640, 120), color=(255, 255, 255))
    ImageDraw.Draw(img).text((20, 30), text, fill=(0, 0, 0), font=ImageFont.load_default(size=48))
    return img.convert(mode)


def test_extract_text_from_blank_returns_empty_string():
    assert extract_text(_blank_image()) == ""


def test_extract_text_reads_text():
    result = extract_text(_text_image("Hello World"))
    assert "Hello" in result and "World" in result


def test_extract_text_reads_every_line_of_small_text():
    # RapidOCR's angle classifier reads some small lines upside down.
    lines = [
        "Yesterday the search index was rebuilt from scratch, so results",
        "should now include every note that was added over the weekend.",
        "Please check that older meetings still appear near the top,",
        "and tell me if a page you expect to see is missing.",
        "The next release changes how the timeline groups short visits.",
        "Two visits to the same window within a minute become one entry,",
        "which keeps the day readable without hiding any real work.",
        "Nothing is deleted: the original records stay on this computer.",
        "Battery use is lower when the screen has not changed for a while.",
        "Let me know before Tuesday if the wording needs another review.",
    ]
    img = Image.new("RGB", (560, 240), color=(255, 255, 255))
    ImageDraw.Draw(img).text(
        (20, 12), "\n".join(lines), fill=(0, 0, 0), font=ImageFont.load_default(size=12), spacing=8
    )
    words = " ".join(lines).split()
    found = set(extract_text(img).split())
    recall = sum(word in found for word in words) / len(words)
    assert recall > 0.95


def test_extract_text_accepts_non_rgb_images():
    # Screenshots can arrive as RGBA (or grayscale); OCR must not choke on them.
    assert "Hello" in extract_text(_text_image("Hello World", mode="RGBA"))
    assert "Hello" in extract_text(_text_image("Hello World", mode="L"))


def test_extract_text_returns_empty_string_when_ocr_fails():
    with patch("brn_daemon.ocr._engine", side_effect=RuntimeError("boom")):
        assert extract_text(_text_image("Hello World")) == ""


def test_is_text_sparse_true_for_empty():
    assert is_text_sparse("") is True
    assert is_text_sparse("   ") is True
    assert is_text_sparse("ab") is True


def test_is_text_sparse_false_for_content():
    assert is_text_sparse("This is a normal sentence with enough text.") is False
