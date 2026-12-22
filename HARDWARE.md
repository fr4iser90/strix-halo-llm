# Hardware & backends

**This repo targets AMD Strix Halo (UMA).** Chat runs on gufo (native install
preferred, Docker fallback); llama.cpp serves the RAG parts through a Vulkan
image (`engines/llama-cpp/compose.yaml`, `--profile rag`). Optional AMD
alternate: ROCm (`compose.rocm.yaml`). There is **no NVIDIA/CUDA stack** here —
Halo has no NVIDIA GPU.

Other AMD machines / forks: same tooling, publish your own `docs/` after local
benches.

## Which file to use

| Host | Stack | Notes |
|------|-------|-------|
| **AMD Strix Halo / UMA** (default) | gufo + `engines/llama-cpp/compose.yaml` (`--profile rag`) + CPU containers (piper / whisper / comfyui / sidecar) | GTT/UMA; budgets: [`setup.md`](setup.md) |
| **AMD + ROCm** | llama part via `compose.rocm.yaml` + `Dockerfile.rocm` | gfx override in compose; adjust `HSA_OVERRIDE_GFX_VERSION` for non-gfx1151 |
| **CPU-only / smoke** | same stacks, tiny models | `./bench throughput --cpu` where supported |

Engines layout: [`engines/README.md`](engines/README.md). Do **not** start
Vulkan and ROCm compose projects on the same ports at once.

## Same everywhere (INI + bench + Pages)

| Piece | Role |
|-------|------|
| `engines/llama-cpp/models-embeddings.ini` / `models-extractor.ini` | RAG weights/params (templates: `presets/ini/`; refresh: `./bench sync-models`) |
| `MODELS_DIR` | Host GGUF root (default `./models`, Jarvis `~/data/models/gguf`) |
| `./bench …` | smoke · audio · image · mix · throughput · index · publish |
| `output/bench/` | local results (gitignored) |
| `./bench publish` → `docs/` | GitHub Pages for **this** host |

Comparability: `host.json` (GPU, RAM, backend, llama.cpp pin) via
`./bench probe-host`. Numbers from a Halo box are not "your" results on a
different machine.

## Context expectations

| Machine class | Sensible chat context to try first |
|---------------|-----------------------------------|
| Strix Halo ~96–128 GiB UMA | 262k with 1–4 gufo sessions (measured: 4 × 262k fits) |
| Discrete AMD 24 GiB VRAM | 16k–64k for 30B-class Q4/Q5 |
| 8–12 GiB VRAM | small models / heavy quant / lower context |

The dashboard's "GTT" wording is UMA-oriented; on discrete VRAM treat memory
columns as **device memory pressure** and prefer shorter context grids.

## Forks & Pages

1. Enable Pages once: **Settings → Pages → Deploy from a branch → `main` / `/docs`**
2. Run benches on **your** hardware
3. `./bench index && ./bench publish` → commit `docs/` → push

You keep the tooling; you replace the published numbers.

## Related

- RAM/GTT budgets & tight-memory playbook: [`setup.md`](setup.md)
- Engines layout: [`engines/README.md`](engines/README.md)
- Bench CLI: [`tools/bench/README.md`](tools/bench/README.md)
- Full-load measurement: [`tools/bench/mix/FULLLOAD.md`](tools/bench/mix/FULLLOAD.md)