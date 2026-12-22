#!/usr/bin/env bash
# Image-Generierungs-Bench: s/Bild für ComfyUI (Qwen-Image-2.1-Turbo) und die
# gufo Image-Extension. Like `./bench audio` für Bilder.
#
#   ./bench image                          # comfyui :8189, 3× 1024x1024
#   ./bench image --sizes 1024x1024,1328x1328 --runs 2
#   ./bench image --cold                   # erster Lauf = Modell-Load inkl.
#   ./bench image --engine gufo-image      # gufo serve image (GUFO_IMAGE_BASE_URL)
#
# Lifecycle: comfyui wird geborret wenn :8189 antwortet (Daily-Stack stört
# nicht); sonst compose up. gufo-image wird nicht gestartet — Server muss
# laufen (gufo serve image --model qwen-image-2.1-turbo --port <PORT>).
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../../.." && pwd)"
if [[ -f "$ROOT/.env" ]]; then
  set -a
  # shellcheck disable=SC1091
  source "$ROOT/.env"
  set +a
fi

PROJECT_ROOT="$ROOT"
# shellcheck source=../lib/paths.sh
source "$ROOT/tools/bench/lib/paths.sh"
# shellcheck source=../lib/lifecycle.sh
source "$ROOT/tools/bench/lib/lifecycle.sh"
# shellcheck source=../lib/python.sh
source "$ROOT/tools/bench/lib/python.sh"

OUT_ROOT="${BENCH_OUT:-$ROOT/output/bench/image}"
STAMP="$(date -u +%Y%m%dT%H%M%SZ)"

die() { printf '[bench image] error: %s\n' "$*" >&2; exit 1; }
log() { printf '[bench image] %s\n' "$*"; }

usage() {
  cat <<'EOF'
Usage: ./bench image [options]

Options:
  --engine NAME       comfyui (default) | gufo-image
  --sizes LIST        z.B. 1024x1024 oder 1024x1024,1328x1328 (default 1024x1024)
  --runs N            Läufe pro Größe (default 3)
  --cold              Engine vor erstem Lauf neu starten → Modell-Load mitmessen
  --prompt TEXT       einzelner Prompt (Rotation aus Default-Prompts wenn leer)
  --prompt-file FILE  Prompts, eine Zeile pro Prompt
  --steps N           gufo-image: Steps (Turbo: 8; comfyui-turbo ist fest 8)
  --out DIR           default output/bench/image
  -h|--help

Env:
  GUFO_IMAGE_BASE_URL   gufo-image Server (default http://127.0.0.1:8090)
  GUFO_IMAGE_MODEL      served model id (default Qwen-Image-2.1-Turbo)
  BENCH_ENGINE_KEEP=1   comfyui-Container nach Bench laufen lassen
EOF
}

ENGINE="comfyui"
SIZES="1024x1024"
RUNS=3
COLD=0
PROMPT=""
PROMPT_FILE=""
STEPS=""
OUT="$OUT_ROOT"

while [[ $# -gt 0 ]]; do
  case "$1" in
    -h|--help|help) usage; exit 0 ;;
    --engine) shift; ENGINE="${1:?}"; shift ;;
    --sizes) shift; SIZES="${1:?}"; shift ;;
    --runs) shift; RUNS="${1:?}"; shift ;;
    --cold) COLD=1; shift ;;
    --prompt) shift; PROMPT="${1:?}"; shift ;;
    --prompt-file) shift; PROMPT_FILE="${1:?}"; shift ;;
    --steps) shift; STEPS="${1:?}"; shift ;;
    --out) shift; OUT="${1:?}"; shift ;;
    *) die "unknown arg: $1" ;;
  esac
done

ENGINE="$(bench_engine_normalize "$ENGINE")"
case "$ENGINE" in
  comfyui|gufo-image) ;;
  *) die "unknown engine: $ENGINE (comfyui|gufo-image)" ;;
esac
[[ "$STEPS" == "8" || -z "$STEPS" ]] || \
  log "hint: Turbo läuft mit 8 Steps — --steps $STEPS wird ignoriert/400 (comfyui: fest 8)"

RUN_DIR="$OUT/$ENGINE-$STAMP"
mkdir -p "$RUN_DIR"

if [[ -n "$PROMPT" ]]; then
  printf '%s\n' "$PROMPT" >"$RUN_DIR/prompts.txt"
elif [[ -n "$PROMPT_FILE" ]]; then
  [[ -f "$PROMPT_FILE" ]] || die "prompt file missing: $PROMPT_FILE"
  cp "$PROMPT_FILE" "$RUN_DIR/prompts.txt"
fi

export IMAGE_ENGINE="$ENGINE"
export IMAGE_SIZES="$SIZES"
export IMAGE_RUNS="$RUNS"
export IMAGE_COLD="$COLD"
export IMAGE_OUT="$RUN_DIR"
[[ -n "$STEPS" ]] && export IMAGE_STEPS="$STEPS"
if [[ -s "$RUN_DIR/prompts.txt" ]]; then
  export IMAGE_PROMPTS="$(cat "$RUN_DIR/prompts.txt")"
fi

if [[ "$ENGINE" == "comfyui" ]]; then
  export BENCH_ENGINE=comfyui
  export IMAGE_BASE="${COMFY_BASE_URL:-http://127.0.0.1:${COMFY_PUBLISH_PORT:-8189}}"
  bench_engine_prepare comfyui || die "comfyui prepare failed"
  if [[ "$COLD" == "1" ]]; then
    log "--cold: restarte comfyui (erster Lauf = Modell-Load inkl.)"
    engine_comfyui_restart || die "comfyui restart failed"
  fi
  trap 'bench_engine_cleanup comfyui' EXIT
else
  export IMAGE_BASE="${GUFO_IMAGE_BASE_URL:-http://127.0.0.1:8090}"
  export IMAGE_MODEL="${GUFO_IMAGE_MODEL:-Qwen-Image-2.1-Turbo}"
fi

log "engine=$ENGINE base=$IMAGE_BASE sizes=$SIZES runs=$RUNS cold=$COLD"
rc=0
bench_python "$ROOT/tools/bench/image/lib/image_run.py" || rc=$?
trap - EXIT

if [[ "$rc" == "0" ]]; then
  log "done → $RUN_DIR (summary.json, runs.jsonl, images/)"
else
  log "FEHLER (rc=$rc) — siehe $RUN_DIR"
fi
exit "$rc"