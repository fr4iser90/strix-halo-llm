# INI presets (templates)

Copy into `engines/llama-cpp/` (live files are gitignored):

```bash
cp engines/llama-cpp/presets/ini/models.ini engines/llama-cpp/
# edit paths to match MODELS_DIR (default ./models/gguf → /models/chat/… in container)
```

Templates: `models.ini` — Qwen4-35B-A3B daily chat (:11535).
Embeddings (:11536) / extractor (:11539) INIs: `./bench sync-models` fills
them from the models tree (disk scan), or hand-write next to compose.

Legacy templates (sticky coder, lab, bench-a/b) were removed with the
model-comparison suites — Qwen4 is the only chat stack now (git history).