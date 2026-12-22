# Engines

One compose glue per engine, all started the same way: `./stack up <engine>`.

| Engine | Port | Role | Start |
|--------|------|------|-------|
| `gufo` | 8080 (+ rerank 11540) | **Chat** — Qwen4-35B-A3B · MTP · vision mmproj | `./stack up gufo` — a native install wins if `:8080` already answers |
| `llama-cpp` | 11536 / 11539 | **RAG only** — embeddings + extractor (Vulkan image) | `LLAMA_SERVICES=llama-embeddings,llama-extractor ./stack up llama` |
| `piper` | 9001 | TTS (CPU, ms latency) | `./stack up piper` |
| `whisper-cpp` | 9000 | STT (Vulkan GPU default, CPU opt-out) | `./stack up whisper` |
| `comfyui` | 8189 | Image generation | `./stack up comfyui` |

Every engine follows the same contract:

| Piece | Path |
|-------|------|
| Compose | `engines/<name>/compose.yaml` |
| Lifecycle adapter | `tools/bench/lib/engines/<id>.sh` (`prepare` / `cleanup` / `base_url`) |
| Start / stop / status | `./stack up\|down\|status <name>` |
| Health | `./bench smoke <name>` |

## Measuring

| Suite | Command |
|-------|---------|
| HTTP health | `./bench smoke [engines]` |
| TTS latency / STT RTF | `./bench audio --engine piper\|whisper` |
| Image s/Bild cold/warm | `./bench image --engine comfyui\|gufo-image` |
| PP/TG | `./bench throughput --vulkan\|--rocm\|--cpu -m …` |
| **Simultaneous** chat+image+STT+TTS+rerank+embed+vision | `./bench mix` (BYO live stack); full-load chain: `tools/bench/mix/fullrun.sh` |

## llama.cpp backend

Vulkan (default): `engines/llama-cpp/compose.yaml`, image `llama-cpp-vulkan-nix`
built with `./scripts/fetch-llama.sh && engines/llama-cpp/build-nix-image.sh`
(the only Nix step in the repo). ROCm alternate: `compose.rocm.yaml` +
`Dockerfile.rocm`. Only the `rag` profile remains (embeddings/extractor); the
chat router on `:11535` is experimental, **not** part of the default stack.

## gufo: native vs Docker

Native (systemd) is preferred: `engines/gufo/install/install.sh
[--enable llm,rerank,asr,tts,image]`. The Docker path
(`engines/gufo/compose.yaml`) pulls
`ghcr.io/gufo-org/toolboxes/gufo-runtime:latest` — Qwen4 support needs a gufo
build ≥ `1f7792b` (qwen4exp); if the pulled image is older, build
`engines/gufo/Dockerfile` or use the native install. `./stack up gufo` skips
the container entirely when something already answers on `:8080`.

## Weights

`MODELS_ROOT/gguf` → `/models` inside the gufo and llama containers;
`TTS_MODELS` → piper; `STT_MODELS` → whisper; ComfyUI weights separately via
`engines/comfyui/download-models.sh`. Layout and download commands: root
[`README.md`](../README.md).