#!/usr/bin/env bash
# Throughput isolation: stop daily services, restore after.
# llama-bench and llama-serve share the GPU, so the chat router is stopped
# (snapshot) and restored afterwards.
#
#   source "$PROJECT_ROOT/tools/bench/throughput/lib/server.sh"
#   throughput_bench_prepare
#   # … llama-bench …
#   throughput_bench_cleanup
set -euo pipefail

: "${PROJECT_ROOT:?PROJECT_ROOT required}"

# shellcheck source=../../lib/paths.sh
source "$PROJECT_ROOT/tools/bench/lib/paths.sh"

THROUGHPUT_BENCH_READY="${THROUGHPUT_BENCH_READY:-0}"

throughput_log() { printf '[bench throughput] %s\n' "$*"; }

throughput_bench_prepare() {
  if [[ "${THROUGHPUT_SKIP_BENCH:-0}" == "1" ]]; then
    throughput_log "THROUGHPUT_SKIP_BENCH=1 — no router lifecycle"
    return 0
  fi
  if [[ "$THROUGHPUT_BENCH_READY" == "1" ]]; then
    return 0
  fi
  if ! command -v docker >/dev/null 2>&1; then
    throughput_log "docker missing — skip stop routers"
    THROUGHPUT_BENCH_READY=1
    export THROUGHPUT_BENCH_READY
    return 0
  fi
  throughput_log "stop daily routers so llama-bench owns the GPU"
  # shellcheck source=../../lib/lifecycle.sh
  source "$PROJECT_ROOT/tools/bench/lib/lifecycle.sh"
  bench_engine_stop_stickys llama.cpp
  THROUGHPUT_BENCH_READY=1
  export THROUGHPUT_BENCH_READY
}

throughput_bench_cleanup() {
  if [[ "${THROUGHPUT_SKIP_BENCH:-0}" == "1" ]]; then
    return 0
  fi
  if [[ "$THROUGHPUT_BENCH_READY" != "1" ]]; then
    return 0
  fi
  [[ "${THROUGHPUT_NO_RESTORE:-${BENCH_NO_RESTORE:-0}}" == "1" ]] && return 0
  THROUGHPUT_BENCH_READY=0
  export THROUGHPUT_BENCH_READY
  # shellcheck source=../../lib/routers.sh
  source "$PROJECT_ROOT/tools/bench/lib/routers.sh"
  bench_restore_after_throughput || true
}