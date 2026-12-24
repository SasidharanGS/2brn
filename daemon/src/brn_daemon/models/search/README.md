# Built-in search model

[snowflake-arctic-embed-xs](https://huggingface.co/Snowflake/snowflake-arctic-embed-xs) by
Snowflake, licensed under Apache 2.0 (see `LICENSE`). Unmodified files from revision
`d8c86521100d3556476a063fc2342036d45c106f`:

| File | From | SHA-256 |
|---|---|---|
| `model.onnx` | `onnx/model_quantized.onnx` | `e6aa5e656466a73d7c3111e9a3378bd13e5b93af30eaac2b3f13fd56692589a1` |
| `tokenizer.json` | `tokenizer.json` | `91f1def9b9391fdabe028cd3f3fcc4efd34e5d1f08c3bf2de513ebb5911a1854` |

To use a different model, replace the files and change `MODEL_ID` in `search_model.py` (the
index is rebuilt by itself), and measure `DISTANCE_CUTOFF` in `search_index.py` again.
