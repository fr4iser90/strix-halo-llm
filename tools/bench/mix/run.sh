#!/usr/bin/env bash
# Mix-Bench: LLM + Image-Gen + STT + TTS (+Rerank/Embeddings/Vision) SIMULTAN.
# Rampen mit fester Job-Liste über den Live-Stack (BYO — wird nichts gestartet
# oder gestoppt; derDaily-Stack läuft unverändert weiter, nur unter Last).
#
#   ./bench mix                      # llm → audio → llm-image → full (Defaults)
#   ./bench mix --quick              # Smoke-Skala: 6/2/2/2/2/2 Jobs
#   ./bench mix --phases llm,full --chat 10 --images 3
#   ./bench mix --phases llm-image   # nur eine Phase
#
# Phasen (tools/bench/mix/mix_run.py):
#   llm         Chat-Baseline (TTFT/Decode)
#   audio       STT/TTS-Baseline (RTF/Latenz)
#   llm-image   Chat + Bildgenerierung parallel
#   full        alles parallel (+rerank/embeddings/vision falls da)
#
# Output: output/bench/mix/<stamp>/{runs.jsonl,timeline.csv,phases in
# summary.json,summary.md} + latest/mix-summary.json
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
# shellcheck source=../lib/python.sh
source "$ROOT/tools/bench/lib/python.sh"

OUT_ROOT="${BENCH_OUT:-$ROOT/output/bench/mix}"
STAMP="$(date -u +%Y%m%dT%H%M%SZ)"

die() { printf '[bench mix] error: %s\n' "$*" >&2; exit 1; }
log() { printf '[bench mix] %s\n' "$*"; }

usage() {
  cat <<'EOF'
Usage: ./bench mix [options]

Options:
  --phases LIST     llm,audio,llm-image,full (default: alle, in dieser Reihenfolge)
  --chat N          Chat-Requests pro Phase mit LLM   (default 20)
  --images N        Bildgenerierungen pro Phase       (default 5)
  --stt N           Whisper-Transkriptionen           (default 5)
  --tts N           Piper-Synthesen                   (default 5)
  --rerank N        Rerank-Abfragen (full, optional)  (default 5)
  --embed N         Embedding-Batches (full, optional)(default 5)
  --workers N       parallele Chat-Worker             (default 2)
  --quick           Smoke-Skala: alle Jobs = 2, chat=6
  --out DIR         default output/bench/mix
  -h|--help

Env (Endpoints):
  MIX_LLM_URL (:8080) · MIX_COMFY_URL (:8189) · MIX_WHISPER_URL (:9000)
  MIX_PIPER_URL (:9001) · MIX_RERANK_URL (:11540) · MIX_EMBED_URL (:11536)
  MIX_SIDECAR_URL (:9105, Power/Temp — optional)
  MIX_MIN_MEM_GIB (default 8) · MIX_WARN_DEGRADE_PCT (default 30)
  MIX_VISION=0 — Vision-Probe in 'full' aus
EOF
}

PHASES=""
N_CHAT=""
N_IMAGE=""
N_STT=""
N_TTS=""
N_RERANK=""
N_EMBED=""
WORKERS=""
QUICK=0
OUT="$OUT_ROOT"

while [[ $# -gt 0 ]]; do
  case "$1" in
    -h|--help|help) usage; exit 0 ;;
    --phases) shift; PHASES="${1:?}"; shift ;;
    --chat) shift; N_CHAT="${1:?}"; shift ;;
    --images) shift; N_IMAGE="${1:?}"; shift ;;
    --stt) shift; N_STT="${1:?}"; shift ;;
    --tts) shift; N_TTS="${1:?}"; shift ;;
    --rerank) shift; N_RERANK="${1:?}"; shift ;;
    --embed) shift; N_EMBED="${1:?}"; shift ;;
    --workers) shift; WORKERS="${1:?}"; shift ;;
    --quick) QUICK=1; shift ;;
    --out) shift; OUT="${1:?}"; shift ;;
    *) die "unknown arg: $1" ;;
  esac
done

if [[ "$QUICK" == "1" ]]; then
  : "${N_CHAT:=6}" "${N_IMAGE:=2}" "${N_STT:=2}" "${N_TTS:=2}" \
    "${N_RERANK:=2}" "${N_EMBED:=2}"
fi

export MIX_STAMP="$STAMP"
export MIX_PHASES="${PHASES:-llm,audio,llm-image,full}"
export MIX_N_CHAT="${N_CHAT:-20}"
export MIX_N_IMAGE="${N_IMAGE:-5}"
export MIX_N_STT="${N_STT:-5}"
export MIX_N_TTS="${N_TTS:-5}"
export MIX_N_RERANK="${N_RERANK:-5}"
export MIX_N_EMBED="${N_EMBED:-5}"
export MIX_CHAT_WORKERS="${WORKERS:-2}"
export MIX_LLM_URL="${MIX_LLM_URL:-http://127.0.0.1:${GUFO_PUBLISH_PORT:-8080}}"
export MIX_COMFY_URL="${MIX_COMFY_URL:-http://127.0.0.1:${COMFY_PUBLISH_PORT:-8189}}"
export MIX_WHISPER_URL="${MIX_WHISPER_URL:-http://127.0.0.1:${WHISPER_PUBLISH_PORT:-9000}}"
export MIX_PIPER_URL="${MIX_PIPER_URL:-http://127.0.0.1:${PIPER_PUBLISH_PORT:-9001}}"
export MIX_RERANK_URL="${MIX_RERANK_URL:-http://127.0.0.1:${GUFO_RERANK_PORT:-11540}}"
export MIX_EMBED_URL="${MIX_EMBED_URL:-http://127.0.0.1:${LLAMA_EMBEDDINGS_PORT:-11536}}"
export MIX_SIDECAR_URL="${MIX_SIDECAR_URL:-http://127.0.0.1:${SIDECAR_PORT:-9105}}"

RUN_DIR="$OUT/$STAMP"
mkdir -p "$RUN_DIR"
export MIX_OUT="$RUN_DIR"

# Kurz-Vorschau (informell — mix_run.py prüft required-Services nochmal hart).
log "endpoint-Vorschau:"
probe() {
  local name="$1" url="$2"
  if curl -sfS --max-time 3 "$url" >/dev/null 2>&1 \
    || curl -s -o /dev/null --max-time 3 "$url" >/dev/null 2>&1; then
    printf '  OK   %-8s %s\n' "$name" "$url"
  else
    printf '  --   %-8s %s\n' "$name" "$url"
  fi
}
probe "llm"     "${MIX_LLM_URL}/v1/models" || true
probe "comfy"   "${MIX_COMFY_URL}/system_stats" || true
probe "whisper" "${MIX_WHISPER_URL}/" || true
probe "piper"   "${MIX_PIPER_URL}/" || true
probe "rerank"  "${MIX_RERANK_URL}/v1/models" || true
probe "embed"   "${MIX_EMBED_URL}/v1/models" || true
probe "sidecar" "${MIX_SIDECAR_URL}/health" || true

log "phases=$MIX_PHASES chat=$MIX_N_CHAT image=$MIX_N_IMAGE stt=$MIX_N_STT tts=$MIX_N_TTS rerank=$MIX_N_RERANK embed=$MIX_N_EMBED workers=$MIX_CHAT_WORKERS"
log "live stack wird NICHT gestartet/gestoppt (BYO) — Ergebnisse → $RUN_DIR"

rc=0
bench_python "$ROOT/tools/bench/mix/mix_run.py" || rc=$?

if [[ -f "$RUN_DIR/summary.md" ]]; then
  echo ""
  cat "$RUN_DIR/summary.md"
fi
if [[ "$rc" == "0" ]]; then
  log "done → $RUN_DIR (summary.md, summary.json, runs.jsonl, timeline.csv)"
else
  log "mix-Lauf mit rc=$rc beendet (FAIL?) — Details: $RUN_DIR/summary.json"
fi
exit "$rc"