# Gufo — supported models (engine allowlist)

Gufo is **not** “any GGUF”. Upstream only ships/optimizes a fixed set.
Source of truth: [gufo-org/gufo → docs/models](https://github.com/gufo-org/gufo/tree/main/docs/models)

Weights download: root [`models.catalog.tsv`](../../models.catalog.tsv) section
`# --- Gufo (engine allowlist) ---` + this file. Active pick: `.env` → `GUFO_MODEL`
(+ optional `GUFO_DFLASH_MODEL` / `GUFO_SPECULATIVE`).

| Family | Modes | Primary weights (HF) | Hub path under `MODELS_ROOT` |
|--------|-------|----------------------|------------------------------|
| **Qwen4 35B-A3B** (daily) | AR, MTP (eigener Kopf), images | Unsloth `Qwen4-35B-A3B-GGUF` UD-Q4_K_XL (2 Shards) · `mmproj-BF16` · `MTP/mtp-…-Q8_0` · oder `gufo model install qwen4-35b-a3b-q4` | `gguf/chat/large/` |
| **Qwen3.8 27B** | AR, DFlash2, images | Unsloth `Qwen3.8-27B-UD-Q4_K_XL` / `UD-Q8_K_XL` · DFlash2 `Qwen3.8-27B-DFlash2-Q4_K_M` · `mmproj-F16` / `mmproj-BF16` | `gguf/chat/large/` (+ dflash beside or same tree) |
| **Qwen3.8 Flash-Next** | AR, MTP, images | Unsloth split `UD-Q4_K_XL` · MTP `mtp-Qwen3.8-Flash-Next-shared-Q8_0` · mmproj | `gguf/chat/large/` |
| **DeepSeek V4 Flash** | AR, DSpark | antirez Flash IQ2XXS + DSpark support GGUF | `gguf/chat/large/` |
| **Qwen3-ASR 1.7B** | STT | Qwen BF16 tree | `gufo model install qwen3-asr` → `~/.local/share/gufo/models` (oder `stt/qwen3-asr/` manuell) |
| **Qwen3-TTS 1.7B** | TTS / clone | CustomVoice / VoiceDesign / Base BF16 | `gufo model install qwen3-tts` (oder `tts/Qwen3-TTS-12Hz-1.7B-Base` manuell) |
| **Qwen-Image-2.1(-Turbo)** | image gen/edit | **nur BF16** — keine int8/fp8/GGUF-Variante (docs/models/qwen-image-2.1.md, verifiziert 29.12.2026); Turbo ~32,5 GB · Base ~33,1 GB · License: Qwen Research (non-commercial) | Checkpoint lädt `gufo serve image --model qwen-image-2.1-turbo` beim ersten Lauf selbst (kein `model install` dokumentiert) |
| **MiniMax H3** | video/audio | FL2VA pipeline | separate tree (in progress upstream) |

Default hub smoke / daily stack (Qwen4 — gemessener Jarvis-Lauf 2026-12):

```bash
GUFO_MODELS=$MODELS_ROOT/gguf
GUFO_MODEL=/models/chat/large/Qwen4-35B-A3B-UD-Q4_K_XL-00001-of-00002.gguf
GUFO_MMPROJ=/models/chat/large/Qwen4-35B-A3B-mmproj-BF16.gguf
GUFO_SPECULATIVE=mtp          # eigener MTP-Kopf (nicht Flash-Next-shared)
GUFO_SESSIONS=4
GUFO_EXTRA_ARGS=--context 262144 --max-tokens 32768
```

Gufo allocates KV **per session** (not a shared pool). Qwen4-35B-A3B trägt
**4×262144** auf Builds ≥ 1f7792b (Qwen4/qwen4exp-Engine). Ältere Builds oder
Flash-Next → `GUFO_SESSIONS=1` (oder deutlich kleineres `--context`, sonst OOM /
`state capacity` errors).

`gufo model install <ID>` zieht Extension-Artefakte (IDs: `qwen4-35b-a3b-q4` ·
`qwen3-asr` · `qwen3-tts` · `qwen-image-2.1-turbo` · `qwen3-reranker-0.6b` · …)
nach `~/.local/share/gufo/models` (`gufo model list`). `serve asr/tts/rerank/
image` nehmen die IDs direkt; `serve llm` nur GGUF-**Pfade**.

Lab alternate (27B Q8 + DFlash2):

```bash
GUFO_MODEL=/models/chat/large/Qwen3.8-27B-UD-Q8_K_XL.gguf
# GUFO_SPECULATIVE=dflash2
# GUFO_DFLASH_MODEL=/models/chat/large/Qwen3.8-27B-DFlash2-Q4_K_M.gguf
```

Do **not** point Gufo at random llama sticky GGUFs (Qwen3.6 MTP sticky, Nemotron, …) — unsupported here even if the file is GGUF.
