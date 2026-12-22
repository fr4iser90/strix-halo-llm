#!/usr/bin/env bash
# Lädt die Qwen-Image-2.1-Turbo-Gewichte (int8_convrot) aus dem offiziellen
# Comfy-Org-Repo nach ${COMFY_MODELS:-${COMFY_DATA:-$HOME/Documents/Comfyui/data}/models}.
#
#   ./engines/comfyui/download-models.sh            # alle drei Dateien
#   COMFY_DATA=~/data/comfyui ./engines/comfyui/download-models.sh
#
# Größen: diffusion ~7,3 GB · text_encoder ~9,4 GB · vae ~0,7 GB.
# curl -C - machtabbruch-sichere Fortsetzung.
set -euo pipefail

BASE="${COMFY_HF_BASE:-https://huggingface.co/Comfy-Org/Qwen-Image-2.1/resolve/main}"
DEST="${COMFY_MODELS:-${COMFY_DATA:-$HOME/Documents/Comfyui/data}/models}"
mkdir -p "$DEST/diffusion_models" "$DEST/text_encoders" "$DEST/vae"
cd "$DEST"

FILES=(
  "diffusion_models/qwen_image_2.1_turbo_int8_convrot.safetensors"
  "text_encoders/qwen3vl_8b_int8_convrot.safetensors"
  "vae/qwen_image_2.1_vae_bf16.safetensors"
)

for f in "${FILES[@]}"; do
  if [[ -s "$f" ]]; then
    echo "[skip] $f existiert bereits ($(du -h "$f" | cut -f1))"
    continue
  fi
  echo "[download] Start: $f ($(date +%T))"
  curl -sSL -C - --retry 3 -o "$f" "$BASE/$f" || { echo "[download] FEHLER bei $f" >&2; exit 1; }
  echo "[download] Fertig: $f ($(date +%T))"
done
echo "Alle Qwen-Image-2.1-Gewichte unter: $DEST"