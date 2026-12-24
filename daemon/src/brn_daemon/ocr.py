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
# threads at once, the engine isn't documented as thread-safe, and one frame at
# a time keeps OCR in the background.
_lock = threading.Lock()


@cache
def _engine() -> RapidOCR:
    """Load the models once, on first use (not at import, so start-up stays fast)."""
    # RapidOCR's defaults suit photographed documents; these suit screens.
    return RapidOCR(
        params={
            # It warns about every screen without text, which is normal.
            "Global.log_level": "error",
            # Nearly all screen text is upright, and the angle classifier turns some
            # small lines upside down, so they come out as gibberish. The price: a
            # label that reads bottom to top (a chart's y axis) does instead.
            "Global.use_cls": False,
            # A batch is padded to its widest line and a short line to the width
            # below, and the model spends as long on padding as on text.
            "Rec.rec_batch_num": 1,
            "Rec.rec_img_shape": [3, 48, 96],
            # The default is every core, with threads that spin while they wait.
            "EngineConfig.onnxruntime.intra_op_num_threads": 2,
        }
    )


def extract_text(image: Image.Image) -> str:
    try:
        with _lock:
            result = _engine()(np.asarray(image.convert("RGB")))
        # The full pipeline (detect → recognise) returns RapidOCROutput;
        # the other output types only come from running a single stage.
        if not isinstance(result, RapidOCROutput):
            return ""
        return "\n".join(result.txts or ()).strip()
    except Exception:
        logger.exception("OCR failed")
        return ""


def is_text_sparse(text: str, min_chars: int = 20) -> bool:
    return len(text.strip()) < min_chars
