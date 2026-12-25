"""The built-in search model: turns text into vectors, on this computer.

It ships with 2brn (``models/search``) and runs on onnxruntime, like OCR, so search
needs no provider, key or network, and changing the chat model never affects it.
"""

import asyncio
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any

import numpy as np
import onnxruntime as ort
from tokenizers import Tokenizer

MODEL_ID = "arctic-embed-xs"  # stored with the index: a new model fills it again
MODEL_DIR = Path(__file__).parent / "models" / "search"
MAX_TOKENS = 512  # the model's limit; longer text is cut
# The model was trained to find passages for questions that start with this.
QUERY_PREFIX = "Represent this sentence for searching relevant passages: "


class SearchModel:
    """Loaded on first use. One worker thread: text is embedded in order, off the event loop."""

    def __init__(self) -> None:
        self._executor = ThreadPoolExecutor(max_workers=1, thread_name_prefix="search-model")
        self._session: ort.InferenceSession | None = None
        self._tokenizer: Any = None  # tokenizers ships no types

    async def embed(self, text: str) -> list[float]:
        return await asyncio.get_running_loop().run_in_executor(self._executor, self._embed, text)

    async def embed_query(self, question: str) -> list[float]:
        """The vector of a question, for searching what `embed` and `embed_batch` stored."""
        return await self.embed(QUERY_PREFIX + question)

    async def embed_batch(self, texts: list[str]) -> list[list[float]]:
        # Queued one at a time, so a question from chat waits for one text, not for all of them.
        return [await self.embed(text) for text in texts]

    def _load(self) -> tuple[ort.InferenceSession, Any]:
        if self._session is None:
            tokenizer = Tokenizer.from_file(str(MODEL_DIR / "tokenizer.json"))
            tokenizer.enable_truncation(MAX_TOKENS)
            options = ort.SessionOptions()
            options.intra_op_num_threads = 2  # stay in the background during a rebuild
            options.enable_cpu_mem_arena = False  # don't hold on to memory between texts
            self._session = ort.InferenceSession(
                str(MODEL_DIR / "model.onnx"),
                options,
                providers=["CPUExecutionProvider"],
            )
            self._tokenizer = tokenizer
        return self._session, self._tokenizer

    def _embed(self, text: str) -> list[float]:
        session, tokenizer = self._load()
        ids = np.array([tokenizer.encode(text).ids], dtype=np.int64)
        hidden = np.asarray(
            session.run(
                None,
                {
                    "input_ids": ids,
                    "attention_mask": np.ones_like(ids),
                    "token_type_ids": np.zeros_like(ids),
                },
            )[0]
        )
        first = hidden[0, 0]  # this model's sentence vector is its first token's
        return (first / np.linalg.norm(first)).tolist()
