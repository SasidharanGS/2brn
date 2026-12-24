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

MODEL_ID = "arctic-embed-xs"  # part of the index's name: a new model gets a new index
MODEL_DIR = Path(__file__).parent / "models" / "search"
MAX_TOKENS = 512  # the model's limit; longer text is cut
BATCH_SIZE = 32
# The model was trained to find passages for questions that start with this.
QUERY_PREFIX = "Represent this sentence for searching relevant passages: "


class SearchModel:
    """Loaded on first use. One worker thread: text is embedded in order, off the event loop."""

    def __init__(self) -> None:
        self._executor = ThreadPoolExecutor(max_workers=1, thread_name_prefix="search-model")
        self._session: ort.InferenceSession | None = None
        self._tokenizer: Any = None  # tokenizers ships no types

    async def embed(self, text: str) -> list[float]:
        return (await self.embed_batch([text]))[0]

    async def embed_query(self, question: str) -> list[float]:
        """The vector of a question, for searching what `embed` and `embed_batch` stored."""
        return await self.embed(QUERY_PREFIX + question)

    async def embed_batch(self, texts: list[str]) -> list[list[float]]:
        return await asyncio.get_running_loop().run_in_executor(self._executor, self._embed, texts)

    def _load(self) -> tuple[ort.InferenceSession, Any]:
        if self._session is None:
            tokenizer = Tokenizer.from_file(str(MODEL_DIR / "tokenizer.json"))
            tokenizer.enable_truncation(MAX_TOKENS)
            tokenizer.enable_padding()
            options = ort.SessionOptions()
            options.intra_op_num_threads = 2  # stay in the background during a rebuild
            options.enable_cpu_mem_arena = False  # don't hold on to memory between batches
            self._session = ort.InferenceSession(
                str(MODEL_DIR / "model.onnx"), options, providers=["CPUExecutionProvider"],
            )
            self._tokenizer = tokenizer
        return self._session, self._tokenizer

    def _embed(self, texts: list[str]) -> list[list[float]]:
        session, tokenizer = self._load()
        vectors: list[list[float]] = []
        for i in range(0, len(texts), BATCH_SIZE):
            encoded = tokenizer.encode_batch(texts[i : i + BATCH_SIZE])
            ids = np.array([e.ids for e in encoded], dtype=np.int64)
            mask = np.array([e.attention_mask for e in encoded], dtype=np.int64)
            hidden = np.asarray(session.run(None, {
                "input_ids": ids, "attention_mask": mask, "token_type_ids": np.zeros_like(ids),
            })[0])
            first = hidden[:, 0]  # this model's sentence vector is its first token's
            vectors += (first / np.linalg.norm(first, axis=1, keepdims=True)).tolist()
        return vectors
