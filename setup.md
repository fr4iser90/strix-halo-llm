# Setup — Strix Halo / unified memory

Hardware notes and **RAM/GTT budgets** for the gufo-first stack on the reference
host. Backends and other AMD machines: [`HARDWARE.md`](HARDWARE.md).

## Hardware (reference host `Jarvis`)

| | Value | Source |
|---|---|---|
| Host | `Jarvis` (NixOS) | hostname |
| System RAM | **~124 GiB** (`MemTotal` 131 007 000 kB) | `/proc/meminfo` |
| Swap | ~27 GiB | `free -h` |
| **GTT (GPU-usable UMA pool)** | **~120 GiB usable** | amdgpu sysfs / `./bench probe-host` (dashboard host view is authoritative) |
| Backend | gufo native + llama.cpp Vulkan image + CPU containers | |

## What lives in memory

| Item | ≈ footprint |
|------|-------------|
| gufo chat — Qwen4-35B-A3B UD-Q4_K_XL + vision mmproj | ~21 GB weights + KV per session |
| gufo KV — `GUFO_SESSIONS` × `GUFO_CONTEXT` | scales with sessions × context; 4 × 262k measured OK (~75 GiB GTT) |
| llama.cpp embeddings + extractor | ~3.5 GB, permanently loadable |
| whisper large-v3 | ~3 GB (GPU or CPU) |
| piper voices | ~64 MB each |
| ComfyUI diffusion (burst) | ~18 GiB GTT **on top of** chat during image generation |
| OS + Docker side containers | reserve **12–20 GiB** |

Measured full load (chat + image + STT + TTS + rerank + embeddings + vision at
once, 101/101 jobs): GTT peak **101.2 GiB**, MemAvailable min **5.4 GiB**,
106 W / 101 °C. The verdict floor is `MIX_MIN_MEM_GIB=5` — see
[`tools/bench/mix/FULLLOAD.md`](tools/bench/mix/FULLLOAD.md).

## Budget rules of thumb

- **KV scales with context × sessions.** At 262k context one gufo session is
  expensive; when GTT is tight lower `GUFO_SESSIONS` (4 → 1–2) or
  `GUFO_CONTEXT` (262144 → 65536–131072) in `.env` before dropping services.
- **Image generation is the GTT burst** (~18 GiB over chat). Under simultaneous
  load it contends visibly with chat decode (measured −26 % tok/s full vs solo).
- **Always keep ~12–20 GiB** for OS + side containers (piper, whisper, sidecar).
- RAG services (embeddings/extractor) are small and permanently loadable — they
  are never the reason to cut context.

## What to pick when memory is tight

1. Chat first — gufo is the only chat engine; everything else is optional.
2. Drop image generation (`STACK_ENGINES` without `comfyui`) for headroom.
3. Lower `GUFO_SESSIONS` or `GUFO_CONTEXT` (see rules above).
4. Whisper on CPU (`WHISPER_VULKAN=0`) trades RTF ~0.2 → ~4.5 for its ~3 GiB GTT.

## Deep load measurement

The budget tools are the mix suite: `./bench mix` (simultaneous, BYO live stack)
and the full-load chain `tools/bench/mix/fullrun.sh` (read-only preflight →
sequential run → full run → merge with recomputed verdict). They record per-job
wall time, tokens, TTFT and RTF plus the RAM/GTT/power/temp timeline
(`timeline.csv`, `mix-summary.json`). Published numbers: dashboard sections 2–4.