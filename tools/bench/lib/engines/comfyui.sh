#!/usr/bin/env bash
# Engine adapter: ComfyUI (Bildgenerierung, Qwen-Image-2.1)
# Lifecycle-Vertrag wie piper/gufo: prepare / cleanup / base_url
#
# Default = borrow: läuft :8189 schon (Daily-Stack), wird das Image-Bench
# nicht gestört — wie bei piper. Compose-Up nur wenn nichts antwortet.
#
# Env:
#   COMFY_BASE_URL=http://127.0.0.1:8189
#   COMFY_DATA / COMFY_MODELS   Gewichte-Wurzeln (compose)
#   BENCH_ENGINE_KEEP=1         Container nach Bench laufen lassen
# shellcheck shell=bash

_COMFY_ENG_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
# shellcheck source=../engine.sh
source "$_COMFY_ENG_DIR/../engine.sh"
# shellcheck source=../paths.sh
source "$_COMFY_ENG_DIR/../paths.sh"

COMFY_BASE_URL="${COMFY_BASE_URL:-http://127.0.0.1:${COMFY_PUBLISH_PORT:-8189}}"
COMFY_BASE_URL="${COMFY_BASE_URL%/}"
export COMFY_BASE_URL

COMFY_COMPOSE="${COMFY_COMPOSE:-$ENGINE_COMFYUI_DIR/compose.yaml}"
COMFY_WAIT_TRIES="${COMFY_WAIT_TRIES:-180}"

engine_comfyui_base_url() {
  printf '%s\n' "${COMFY_BASE_URL:-http://127.0.0.1:8189}"
}

engine_comfyui_max_instances() {
  printf '%s\n' "1"
}

engine_comfyui_is_up() {
  curl -sfS --max-time 3 "$(engine_comfyui_base_url)/system_stats" >/dev/null 2>&1
}

engine_comfyui_compose_cmd() {
  local root="${PROJECT_ROOT:?}"
  local file="${COMFY_COMPOSE:-$ENGINE_COMFYUI_DIR/compose.yaml}"
  [[ "$file" != /* ]] && file="${root}/${file}"
  [[ -f "$file" ]] || { printf 'error: missing %s\n' "$file" >&2; return 1; }
  printf '%s\n' "$(cd "$(dirname "$file")" && pwd)/$(basename "$file")"
}

engine_comfyui_compose() {
  local compose compose_dir envf=()
  compose="$(engine_comfyui_compose_cmd)" || return 1
  compose_dir="$(dirname "$compose")"
  [[ -f "${PROJECT_ROOT}/.env" ]] && envf=(--env-file "${PROJECT_ROOT}/.env")
  (cd "$compose_dir" && \
    COMFY_DATA="${COMFY_DATA:-}" \
    COMFY_MODELS="${COMFY_MODELS:-}" \
    COMFY_PUBLISH_PORT="${COMFY_PUBLISH_PORT:-8189}" \
    docker compose "${envf[@]}" -f "$(basename "$compose")" "$@")
}

engine_comfyui_prepare() {
  local url
  url="$(engine_comfyui_base_url)"
  export COMFY_BASE_URL="$url"

  if engine_comfyui_is_up; then
    bench_lifecycle_log "comfyui already up at $url — borrowed"
    export BENCH_ENGINE_BORROWED=1
    return 0
  fi

  command -v docker >/dev/null 2>&1 || {
    printf 'error: docker not found — cannot start comfyui\n' >&2
    return 1
  }
  [[ -d "${COMFY_MODELS:-}" ]] || {
    printf 'error: COMFY_MODELS missing (%s) — ./engines/comfyui/download-models.sh\n' "${COMFY_MODELS:-unset}" >&2
    return 1
  }

  bench_lifecycle_log "comfyui compose up --build (COMFY_MODELS=$COMFY_MODELS)"
  engine_comfyui_compose up -d --build || {
    printf 'error: docker compose up failed for comfyui\n' >&2
    printf 'hint: devices /dev/kfd + /dev/dri, group video/render nötig\n' >&2
    return 1
  }
  export BENCH_ENGINE_BORROWED=0

  local i=0
  while [[ "$i" -lt "${COMFY_WAIT_TRIES}" ]]; do
    if engine_comfyui_is_up; then
      bench_lifecycle_log "comfyui ready at $url"
      return 0
    fi
    i=$((i + 1))
    sleep 1
  done
  printf 'error: comfyui not ready at %s after %ss\n' "$url" "$COMFY_WAIT_TRIES" >&2
  return 1
}

# Cold-Messung: Container neu starten (Modell muss beim ersten Bild neu laden).
engine_comfyui_restart() {
  bench_lifecycle_log "comfyui compose restart (cold run)"
  engine_comfyui_compose restart || return 1
  local i=0
  while [[ "$i" -lt 60 ]]; do
    engine_comfyui_is_up && return 0
    i=$((i + 1))
    sleep 1
  done
  return 1
}

engine_comfyui_cleanup() {
  if [[ "${BENCH_ENGINE_BORROWED:-0}" == "1" ]]; then
    bench_lifecycle_log "comfyui borrowed — not stopping"
    return 0
  fi
  if [[ "${BENCH_ENGINE_KEEP:-0}" == "1" ]]; then
    bench_lifecycle_log "BENCH_ENGINE_KEEP=1 — leaving comfyui up"
    return 0
  fi
  bench_lifecycle_log "comfyui compose stop"
  engine_comfyui_compose stop 2>/dev/null || true
}