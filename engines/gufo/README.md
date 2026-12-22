# Gufo

Single-process OpenAI-compatible server (LLM + Extensions: rerank · asr · tts ·
image). **Daily default: Qwen4-35B-A3B** (UD-Q4_K_XL, eigener MTP-Kopf, Vision-
mmproj, 4×262k Sessions) auf **:8080**. Supported models only — see
[`MODELS.md`](MODELS.md) (upstream [gufo docs/models](https://github.com/gufo-org/gufo/tree/main/docs/models)).

Qwen4/qwen4exp requires a gufo build **≥ 1f7792b** — older GHCR images may not
carry it. Two install paths, both reproducible:

## 1. Native (systemd) — Jarvis path

Binary aus einem gufo-Checkout (`nix build` → `./result/bin/gufo`) oder apt.
Units + Env-File werden gerendert und installiert:

```bash
engines/gufo/install/install.sh                     # llm :8080 + rerank :11540
engines/gufo/install/install.sh --enable llm,rerank,asr,tts,image
engines/gufo/install/install.sh --no-start          # nur installieren + enablen
sudo engines/gufo/install/install.sh --uninstall
```

Config liegt **eine** Stelle: `/etc/strix-halo-llm/gufo.env` (Pfade, Ports,
Flags — Unit-Edits unnötig). Der Script warnt, wenn `:8080` schon belegt ist
(detached `gufo serve`? erst stoppen, dann `systemctl start gufo-llm`).
NixOS: Units in `/etc/systemd/system` überleben Reboots, sind aber nicht
deklarativ — für declarative Setups in ein `systemd.services`-Modul portieren.

## 2. Container (compose / GHCR / Dockerfile)

```bash
cd engines/gufo
docker compose --env-file ../../.env up -d   # GUFO_IMAGE default: ghcr.io/…/gufo-runtime:latest
```

Ist das Image zu alt für Qwen4 (`gufo --version`-listet `qwen4_35b_a3b`?),
entweder `edge`-Tag versuchen oder **from source** bauen:

```bash
docker build -t gufo-local --build-arg GUFO_REF=1f7792b engines/gufo/
# → ROCm-10.1.0-Build, Multi-Stage; erster Build 30–60 min (noch nicht
#   end-to-end validiert — Canonical-Fallback bleibt `nix build` nativ)
```

Unter Docker `GUFO_GROUP_ADD=video` (Default); Podman braucht ggf.
`keep-groups` (compose comments). `ipc: host` ist load-bearing (GPU runtime
stirbt ohne).

## Extensions (`gufo serve …`)

| Dienst | Port | Model-Argument | Gewichte |
|--------|------|----------------|----------|
| rerank | 11540 | Extension-**ID** `qwen3-reranker-0.6b` | `gufo model install qwen3-reranker-0.6b` (1,2 GB) |
| image | 8090 | ID `qwen-image-2.1-turbo` (sonst Diffusers-DIR) | `gufo model install qwen-image-2.1-turbo` (~32,5 GB) |
| asr | 8091 | ID `qwen3-asr` (sonst DIR) | `gufo model install qwen3-asr` (4,7 GB) |
| tts | 8092 | ID `qwen3-tts` (sonst BF16-DIR unter `tts/`) | `gufo model install qwen3-tts` (4,5 GB) |
| **llm** | 8080 | **nur GGUF-Pfade** (`serve llm -m <PATH>`) | Hub `gguf/chat/large/…` oder `gufo model install qwen4-35b-a3b-q4` + Pfad ins Artefakt |

Artefakte landen unter `~/.local/share/gufo/models` (`gufo model list`).
Die Units (`install/systemd/*.template`) lesen Ports/IDs aus `gufo.env`.

Bench-Hooks: `./bench image --engine gufo-image` (`GUFO_IMAGE_BASE_URL=:8090`),
`./bench mix` (BYO — misst asr/tts nur, wenn die Ports laufen; otherwise
whisper/piper).

## Bench

`./bench matrix --engine gufo` (HTTP LLM) · `./bench smoke gufo` ·
`./stack up gufo` **überspringt** compose, wenn `:8080` nativ schon antwortet
(native wins). Allowlist: [`MODELS.md`](MODELS.md).