# whisper.cpp STT

HTTP transcription server on port **9000**.

```bash
# weights: MODELS_ROOT/stt/ggml-large-v3.bin  (./model-dl.sh)
./stack up whisper
```

`STT_MODELS` must be the **host** dir that contains `WHISPER_MODEL` (default `ggml-large-v3.bin`).
`./stack` resolves it absolute and `--force-recreate`s so bind mounts stick.

**GPU (opt-in):** der Default-Build ist CPU-only (gemessen: large-v3 ≈ RTF 2–4,5).
Auf Strix Halo gibt es den Vulkan-Pfad:

```bash
WHISPER_VULKAN=1 WHISPER_DEVICE=Vulkan ./stack up whisper   # rebuild + iGPU
```

`WHISPER_VULKAN=1` baut das Vulkan-Backend (glslc/libvulkan im Image),
`WHISPER_DEVICE=Vulkan` schaltet den Server um; `/dev/dri` ist immer durchgereicht.
