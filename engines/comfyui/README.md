# ComfyUI Engine — Qwen-Image-2.1(-Turbo) Bildgenerierung

Zweiter Bildgenerierungs-Pfad auf Strix Halo: **ComfyUI 0.49.0** auf
`ignatberesnev/comfyui-gfx1151:v0.2` (torch 2.9.1+ROCm 7.2), Host-Port **8189**
(altes Stack-Image 0.15.0 auf 8188 bleibt unangetastet, wenn vorhanden).

| Stück | Zweck |
|---|---|
| `compose.yaml` | Container `comfyui-21`, `/dev/kfd` + `/dev/dri`, Port `${COMFY_PUBLISH_PORT:-8189}` |
| `Dockerfile` | Basis-Image + ComfyUI-Checkout auf `${COMFY_VERSION:-v0.49.0}` (Qwen-Image-2.1-Nodes brauchen ≥ 0.37) |
| `download-models.sh` | Qwen-Image-2.1-Turbo int8_convrot aus `Comfy-Org/Qwen-Image-2.1` (~17,4 GB gesamt) |

## Ersteinrichtung

```bash
./engines/comfyui/download-models.sh   # Gewichte → $COMFY_DATA/models
./stack up comfyui                     # oder: docker compose up -d --build
./bench smoke comfyui                  # Health (/system_stats)
./bench image --engine comfyui         # s/Bild messen (cold/warm)
```

## Pfade (`.env`)

| Var | Default | Bedeutung |
|---|---|---|
| `COMFY_DATA` | `~/Documents/Comfyui/data` (wenn vorhanden, sonst `$MODELS_ROOT/comfyui`) | Wurzel für models/output/input/state |
| `COMFY_MODELS` | `$COMFY_DATA/models` | Gewichte-Store (mit altem Stack teilbar) |
| `COMFY_PUBLISH_PORT` | `8189` | Host-Port |
| `COMFY_VERSION` | `v0.49.0` | ComfyUI-Checkout im Image-Build |

## Workflow-Rezept (Qwen-Image-2.1-Turbo)

`tools/bench/image/lib/comfy.py` baut das API-Prompt aus dem offiziellen
Comfy-Org-Template: UNETLoader + CLIPLoader (type `qwen_image`) + VAELoader →
`TextEncodeQwenImage21` (braucht `resolution`; positive+negative über Slot 0/1)
→ `QwenImage21Cache` (`device`+`dtype`) → CFGGuider (cfg 1) + `ManualSigmas`
(8-TURBO-Sigmas) + euler + `SamplerCustomAdvanced` → VAEDecode → SaveImage.
1024×1024, 8 Steps: ~45 s inkl. Modell-Load (gemessen 2026-12-22, Jarvis).

## Fallen

- NixOS-Hosts haben kein `/bin/bash` in Contex-Scripten — Shebangs hier auf
  `bash`/`sh` bzw. `#!/usr/bin/env bash` (via nix-PATH vorhanden).
- Nach Jarvis-Reboot: kein `restart: always` im alten Setup — dieses compose
  setzt `restart: unless-stopped`.
- `check-comfyui.sh` im Basis-Image kopiert beim Start `pre-cloned → /opt/ComfyUI`;
  ein Image-Rebuild ist erst nach `docker compose build` wirksam.
- Alternative Bildgenerierung ohne ComfyUI: `gufo serve image --model
  qwen-image-2.1-turbo` (BF16 ~32,5 GB, OpenAI-Images-API) — siehe
  `tools/bench/image` (`--engine gufo-image`). Läuft nicht zeitgleich mit dem
  gufo-LLM unter GTT-Druck (sequentiell messen).