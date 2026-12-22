#!/usr/bin/env bash
# Restore routers after benches.
# The snapshot/restore itself is owned by the llama.cpp adapter
# (tools/bench/lib/engines/llama_cpp.sh — stop_daily / restore_daily).
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PROJECT_ROOT="$(cd "$SCRIPT_DIR/../../.." && pwd)"
# shellcheck source=paths.sh
source "$SCRIPT_DIR/paths.sh"
# shellcheck source=python.sh
source "$SCRIPT_DIR/python.sh"

bench_router_log() { printf '[bench] %s\n' "$*"; }

# Restore the stack that was running before a bench (adapter snapshot).
bench_restore_daily() {
  if [[ -f "$SCRIPT_DIR/lifecycle.sh" ]]; then
    # shellcheck source=lifecycle.sh
    source "$SCRIPT_DIR/lifecycle.sh"
    if bench_engine_call llama.cpp restore_daily 2>/dev/null; then
      return 0
    fi
  fi
  # Minimal fallback if adapter missing: chat router only
  local vk="${VK_COMPOSE:-$ENGINE_LLAMA_DIR/compose.yaml}"
  command -v docker >/dev/null 2>&1 || return 0
  bench_router_log "restore Vulkan chat router (fallback)"
  bench_docker_compose "$vk" up -d llama || true
}

bench_restore_after_throughput() {
  [[ "${BENCH_NO_RESTORE:-0}" == "1" ]] && return 0
  bench_restore_daily
}