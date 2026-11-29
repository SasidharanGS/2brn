import logging
import threading
from functools import cache

import numpy as np
from PIL import Image
from rapidocr import RapidOCR
from rapidocr.utils.output import RapidOCROutput

logger = logging.getLogger(__name__)

# RapidOCR runs a small OCR model on onnxruntime. The models ship inside the
# `rapidocr` package, so OCR needs no system install and no download, and it's
# the same engine on every OS.
#
# Calls are serialised: several monitors' frames are OCR'd from executor
# threads at once, the engine isn't documented as thread-safe, and onnxruntime
# already uses every core for a single image.
_lock = threading.Lock()


@cache
def _engine() -> RapidOCR:
    """Load the models once, on first use (not at import, so start-up stays fast)."""
    return RapidOCR(params={"Global.log_level": "warning"})


def extract_text(image: Image.Image) -> str:
    try:
        with _lock:
            result = _engine()(np.asarray(image.convert("RGB")))
        # The full pipeline (detect → classify → recognise) returns RapidOCROutput;
        # the other output types only come from running a single stage.
        if not isinstance(result, RapidOCROutput):
            return ""
        return "\n".join(result.txts or ()).strip()
    except Exception:
        logger.exception("OCR failed")
        return ""


def is_text_sparse(text: str, min_chars: int = 20) -> bool:
    return len(text.strip()) < min_chars
