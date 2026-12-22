#!/usr/bin/env bash
# Shared inference-engine identity for benches.
# All engines: llama.cpp | gufo | piper | whisper | comfyui
#
#   ./bench smoke  [any]
#   ./bench audio  --engine piper|whisper
#   ./bench image  --engine comfyui
#   ./bench mix
#
# Lifecycle: tools/bench/lib/lifecycle.sh + engines/<id>.sh
# shellcheck shell=bash
: "${BENCH_ENGINE:=llama.cpp}"

bench_engine_normalize() {
  local raw="${1:-${BENCH_ENGINE:-llama.cpp}}"
  raw="$(printf '%s' "$raw" | tr '[:upper:]' '[:lower:]' | tr ' _' '--' | sed 's/--*/-/g')"
  case "$raw" in
    ""|llama|llamacpp|llama-cpp|llama.cpp) printf '%s\n' "llama.cpp" ;;
    gufo|gufo-runtime|gufo-org) printf '%s\n' "gufo" ;;
    piper|tts|piper-tts) printf '%s\n' "piper" ;;
    whisper|stt|whisper-cpp|whispercpp) printf '%s\n' "whisper" ;;
    comfy|comfyui|comfy-ui|imagegen|image-gen) printf '%s\n' "comfyui" ;;
    *) printf '%s\n' "$raw" ;;
  esac
}

BENCH_ENGINE="$(bench_engine_normalize "${BENCH_ENGINE:-llama.cpp}")"
export BENCH_ENGINE

bench_engine_known() {
  printf '%s\n' "llama.cpp gufo piper whisper comfyui"
}

bench_engine_is_known() {
  local eng want
  eng="$(bench_engine_normalize "${1:-$BENCH_ENGINE}")"
  for want in $(bench_engine_known); do
    [[ "$eng" == "$want" ]] && return 0
  done
  return 1
}

bench_engine_label() {
  case "$(bench_engine_normalize "${1:-$BENCH_ENGINE}")" in
    llama.cpp) printf '%s\n' "llama.cpp" ;;
    gufo) printf '%s\n' "Gufo" ;;
    piper) printf '%s\n' "Piper TTS" ;;
    whisper) printf '%s\n' "Whisper STT" ;;
    comfyui) printf '%s\n' "ComfyUI Image" ;;
    *) printf '%s\n' "$(bench_engine_normalize "${1:-$BENCH_ENGINE}")" ;;
  esac
}

# Family: llm | audio | image — which suite uses which runner
bench_engine_family() {
  case "$(bench_engine_normalize "${1:-$BENCH_ENGINE}")" in
    piper|whisper) printf '%s\n' "audio" ;;
    comfyui) printf '%s\n' "image" ;;
    *) printf '%s\n' "llm" ;;
  esac
}

bench_engine_default_url() {
  case "$(bench_engine_normalize "${1:-$BENCH_ENGINE}")" in
    gufo) printf '%s\n' "${GUFO_BASE_URL:-http://127.0.0.1:${GUFO_PUBLISH_PORT:-8080}}" ;;
    piper) printf '%s\n' "${PIPER_BASE_URL:-http://127.0.0.1:${PIPER_PUBLISH_PORT:-9001}}" ;;
    whisper) printf '%s\n' "${WHISPER_BASE_URL:-http://127.0.0.1:${WHISPER_PUBLISH_PORT:-9000}}" ;;
    comfyui) printf '%s\n' "${COMFY_BASE_URL:-http://127.0.0.1:${COMFY_PUBLISH_PORT:-8189}}" ;;
    *) printf '%s\n' "${LLAMA_BASE_URL:-http://127.0.0.1:11535}" ;;
  esac
}

# http = OpenAI chat LLM · audio = piper/whisper · image = comfyui · native = llama-server
bench_engine_protocol() {
  case "$(bench_engine_normalize "${1:-$BENCH_ENGINE}")" in
    gufo) printf '%s\n' "http" ;;
    piper|whisper) printf '%s\n' "audio" ;;
    comfyui) printf '%s\n' "image" ;;
    *) printf '%s\n' "native" ;;
  esac
}

bench_engine_resolve() {
  local cli="${1:-}"
  local profile="${2:-}"
  local env_e="${BENCH_ENGINE:-}"
  local pick="llama.cpp"
  if [[ -n "$cli" ]]; then
    pick="$cli"
  elif [[ -n "$env_e" && "$env_e" != "llama.cpp" ]]; then
    pick="$env_e"
  elif [[ -n "$profile" ]]; then
    pick="$profile"
  elif [[ -n "$env_e" ]]; then
    pick="$env_e"
  fi
  pick="$(bench_engine_normalize "$pick")"
  if ! bench_engine_is_known "$pick"; then
    printf 'error: unknown engine %s (known: %s)\n' "$pick" "$(bench_engine_known)" >&2
    return 1
  fi
  printf '%s\n' "$pick"
}