# strix-halo-llm

**Complete local-AI stack for AMD Strix Halo:** clone → install → start → measure.
Chat runs on **gufo** (Qwen4-35B-A3B); llama.cpp serves only the RAG parts
(embeddings + extractor); Piper/whisper cover TTS/STT, ComfyUI image generation.
Every number in this repo is **measured** on a reference host — not estimated.

Repo: <https://github.com/fr4iser90/strix-halo-llm> ·
Dashboard: <https://fr4iser90.github.io/strix-halo-llm/> (published from [`docs/`](docs/))

| Piece | Role |
|-------|------|
| [`./stack`](stack) | Start/stop/status **and** first-boot wizard for any engine combo |
| [`model-dl.sh`](model-dl.sh) | Fetch weights into `MODELS_ROOT/{gguf,stt,tts}` |
| [`./bench`](bench) | Smoke · audio · image · **mix** (simultaneous) · throughput · Pages |
| [`engines/`](engines/) | Compose glue per engine (gufo, llama-cpp, piper, whisper-cpp, comfyui) |
| [`sidecar/`](sidecar/) | Optional power/thermal sampler for `./bench mix` (:9105) |

AMD Strix Halo (UMA) only — Vulkan default, ROCm optional; **no NVIDIA**.
Hardware/GTT budgets: [`HARDWARE.md`](HARDWARE.md) · [`setup.md`](setup.md).

## Services & ports

| Service | Port | Engine | Notes |
|---------|------|--------|-------|
| **Chat LLM** | 8080 | gufo | Qwen4-35B-A3B · MTP · vision mmproj · 4×262k ctx. Native install preferred (`engines/gufo/install/install.sh`), Docker fallback |
| **Embeddings** | 11536 | llama.cpp (Vulkan) | Qwen3-Embedding-4B — RAG part |
| **Extractor** | 11539 | llama.cpp | Agents-K1 — schema/JSON extraction — RAG part |
| **Image generation** | 8189 | ComfyUI | Qwen-Image-2.1-Turbo int8 (weights: `engines/comfyui/download-models.sh`, ~17.4 GB) |
| **TTS** | 9001 | Piper | CPU, millisecond latency; voices per locale from [`models.catalog.tsv`](models.catalog.tsv) |
| **STT** | 9000 | whisper.cpp | large-v3 · GPU (Vulkan) default since 2026-12 · CPU opt-out `WHISPER_VULKAN=0` |
| Rerank | 11540 | gufo extension | optional, manual: `gufo serve rerank --model qwen3-reranker-0.6b` |
| Sidecar | 9105 | [`sidecar/`](sidecar/) | optional sampler for the mix bench: `docker compose -f sidecar/compose.yaml up -d` |

Default stack: `STACK_ENGINES=gufo,llama,piper,whisper,comfyui` with llama.cpp limited
to `LLAMA_SERVICES=llama-embeddings,llama-extractor`. The llama chat router (`:11535`)
is **experimental only** — stack chat runs on gufo. Health check: `./bench smoke`.

## Quick start

```bash
git clone https://github.com/fr4iser90/strix-halo-llm && cd strix-halo-llm
./stack setup
```

The wizard walks you through: **1** stack preset (writes an optional `.env`) →
**2** TTS voice/locale → **3** INI stubs for the llama RAG services →
**4** weight downloads → **5** llama.cpp Vulkan image build (the only Nix step) →
**6** `./stack up` → **7** `./bench smoke`.

Without a `.env` the defaults still apply (`MODELS_ROOT=~/data/models` if that
directory exists, else `./models`; default stack as above). Manual path:

```bash
./model-dl.sh init-dirs && ./model-dl.sh download   # weights
./stack up                                          # start the default stack
./bench smoke                                       # health check
```

Requirements: AMD Strix Halo (reference host: 128 GB unified), Docker + compose,
`curl`. Other AMD machines work with the same tooling; ROCm alternate in
[`HARDWARE.md`](HARDWARE.md).

## Weights layout

```
$MODELS_ROOT/              # default ./models · Jarvis: ~/data/models
├── gguf/                  # MODELS_DIR — gufo + llama.cpp → /models
│   ├── chat/{large,medium,small}/
│   ├── embeddings/
│   ├── extractor/
│   └── multimodal/
├── stt/                   # whisper ggml-large-v3
└── tts/                   # piper voices (.onnx + .json)
```

ComfyUI weights live separately under `COMFY_MODELS`
(`engines/comfyui/download-models.sh`).

## Download models

`model-dl.sh` reads [`models.catalog.tsv`](models.catalog.tsv) (local filename →
HF repo) plus the live `models*.ini`:

```bash
./model-dl.sh list                 # present / missing
./model-dl.sh download             # missing models referenced by the INIs
./model-dl.sh download Qwen4       # partial-name filter (chat, heavy, TTS, STT)
./model-dl.sh download de_DE       # a whole TTS locale
./model-dl.sh install-cli          # huggingface-cli only
```

Gated models: `export HF_TOKEN=hf_...`. Faster downloads:
`pip install hf_transfer && export HF_HUB_ENABLE_HF_TRANSFER=1`.
On NixOS the script falls back to `nix shell nixpkgs#python3Packages.huggingface-hub`.

## Measured numbers (reference host)

Full load = chat (2 parallel workers) + image + STT + TTS + rerank + embeddings +
vision **at once** — 101/101 jobs, 0 errors. Source: `./bench mix` pair
`20261222T195134Z` (sequential) + `20261222T195620Z` (full):

| Service | Solo | Full load | Delta |
|---------|------|-----------|-------|
| Chat decode | 44.2 tok/s | 32.7 tok/s | −26 % |
| Chat TTFT | 0.054 s | 0.077 s | +43 % |
| STT RTF | 0.26 | 0.19 | better under load |
| TTS wall time | 1.00 s | 1.08 s | +8 % |
| Image | 36.5 s/img | 38.5 s/img | +5 % |

Host under full load: GTT peak 101.2 / ~120 GiB usable, MemAvailable min 5.4 GiB,
106 W / 101 °C. Verdict `WARN` (TTFT threshold only). Details:
[`tools/bench/mix/FULLLOAD.md`](tools/bench/mix/FULLLOAD.md) · dashboard sections 2–4.

## Benchmarks (`./bench`)

| Subcommand | Measures |
|---|---|
| `./bench smoke` | HTTP health, all engines |
| `./bench audio` | TTS latency / STT RTF (`--engine piper\|whisper`) |
| `./bench image` | s/image cold/warm + size ladder (`--engine comfyui\|gufo-image`) |
| `./bench mix` | **simultaneous** LLM+image+STT+TTS on the live stack: degradation per service + RAM/GTT/power/temp timeline |
| `./bench throughput` | PP/TG (llama native `--vulkan\|--rocm\|--cpu`; `--list`, `--compare`) |
| `./bench sync-models` | scan `MODELS_DIR` → embeddings/extractor INIs |
| `./bench index` · `./bench publish` | run index → GitHub Pages (`docs/`) |
| `./bench probe-host` | host snapshot (`host.json`) for comparability |

```bash
./bench mix --quick                 # short simultaneous ramp
./bench mix                         # llm → audio → llm-image → full
./bench throughput --vulkan -m Qwen4
./bench index && ./bench publish    # → docs/
```

The full-load chain (read-only preflight → sequential+full run → merge with
recomputed verdict) lives in [`tools/bench/mix/`](tools/bench/mix) — see
[`FULLLOAD.md`](tools/bench/mix/FULLLOAD.md). Verifiable live examples with stored
input/output (the dashboard's source): `python3 tools/bench/examples.py --lang en
--out output/bench/examples-en`.

## Configuration

`.env` is optional — copy [`.env.example`](.env.example); everything works without it.
Key knobs:

- `STACK_ENGINES` / `LLAMA_SERVICES` — which engines come up
- `MODELS_ROOT` / `MODELS_DIR` / `TTS_MODELS` / `STT_MODELS` — weight roots
- `GUFO_MODEL` / `GUFO_MMPROJ` / `GUFO_SESSIONS` / `GUFO_EXTRA_ARGS` — chat model
- `WHISPER_VULKAN` (default `1`) / `WHISPER_DEVICE` — STT backend
- `PIPER_DEFAULT_VOICE` — TTS voice (also selectable per request)
- `COMFY_DATA` / `COMFY_MODELS` / `COMFY_PUBLISH_PORT` — image generation

llama.cpp RAG weights/parameters live in `engines/llama-cpp/models-embeddings.ini`
and `models-extractor.ini` (machine-local, gitignored; templates under
`engines/llama-cpp/presets/ini/`; `./bench sync-models` regenerates from disk).

llama.cpp Vulkan image (the only Nix step): `./scripts/fetch-llama.sh &&
engines/llama-cpp/build-nix-image.sh`; upstream pin: [`docs/llama-pin.md`](docs/llama-pin.md).
ROCm alternate: `engines/llama-cpp/compose.rocm.yaml`.

gufo native install: `engines/gufo/install/install.sh [--enable llm,rerank,asr,tts,image]`.
If something already answers on `:8080`, `./stack up gufo` does **not** start a container.

## API usage

```bash
# Chat (gufo — OpenAI-compatible); model names via GET /v1/models
curl http://localhost:8080/v1/models
curl http://localhost:8080/v1/chat/completions \
  -H "Content-Type: application/json" \
  -d '{"model": "<name from /v1/models>", "messages": [{"role": "user", "content": "Hello"}]}'

# Embeddings (llama.cpp :11536)
curl http://localhost:11536/v1/embeddings \
  -H "Content-Type: application/json" \
  -d '{"model": "Qwen3-Embedding-4B-Q4_K_M", "input": "Hello world"}'

# Extractor (llama.cpp :11539)
curl http://localhost:11539/v1/chat/completions \
  -H "Content-Type: application/json" \
  -d '{"model": "agents-k1", "messages": [{"role": "user", "content": "Entity types: [Person]\n\nText:\nAlice joined Acme Corp."}]}'

# TTS (Piper, voice per request) / STT (whisper.cpp /inference, multipart "file")
curl -X POST http://localhost:9001/audio/speech -H "Content-Type: application/json" \
  -d '{"input": "Hallo Welt", "voice": "de_DE-thorsten-high"}' --output out.wav
curl -X POST http://localhost:9000/inference -F file=@out.wav
```

## Add a model

- **Chat (gufo):** put the GGUF under `$MODELS_ROOT/gguf/chat/…`, point `GUFO_MODEL`
  (and `GUFO_MMPROJ` for vision) in `.env` at it, then `./stack up gufo`.
- **RAG:** drop the GGUF into `MODELS_DIR/{embeddings,extractor}/` and run
  `./bench sync-models`.
- **TTS/STT:** `./model-dl.sh download <locale|filter>`.

Multimodal: keep base `.gguf` and `mmproj-*.gguf` together.

## Notes & publishing

- **Dashboard:** enable once via **Settings → Pages → Deploy from a branch → `main`
  / `/docs`**, then after benches: `./bench publish && git add docs && git commit -m
  "docs: refresh" && git push`. The dashboard includes a hardware snapshot
  (`host.json`) so results stay comparable.
- Community numbers: [strix-benchmarks](https://slb350.github.io/strix-benchmarks/).
- More: [`engines/README.md`](engines/README.md) · [`tools/bench/README.md`](tools/bench/README.md)
  · GTT budgets [`setup.md`](setup.md).