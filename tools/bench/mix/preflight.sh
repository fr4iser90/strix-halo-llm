#!/usr/bin/env bash
# Pre-Flight für den Vollast-Lauf — READ-ONLY, startet/stoppt nichts.
#
# Prüft, ob der Stack bereit für die seq+full-Kette (fullrun.sh) ist:
#   HARD : gufo :8080 · whisper :9000 AUF GPU (Vulkan0 im Log) · comfy :8189
#          MemAvailable >= Floor (Default 8 GiB, wie MIX_MIN_MEM_GIB)
#   SOFT : sidecar :9105 · piper :9001 · rerank :11540 · embed :11536
#   INFO : GTT used/free
#
# Usage: tools/bench/mix/preflight.sh [--allow-cpu-whisper]
# Exit:  0 = bereit · 1 = Hard-Check fehlgeschlagen
set -uo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../../.." && pwd)"
if [[ -f "$ROOT/.env" ]]; then
  set -a
  # shellcheck disable=SC1091
  source "$ROOT/.env"
  set +a
fi

ALLOW_CPU_WHISPER=0
[[ "${1:-}" == "--allow-cpu-whisper" ]] && ALLOW_CPU_WHISPER=1

LLM_URL="http://127.0.0.1:${GUFO_PUBLISH_PORT:-8080}"
COMFY_URL="http://127.0.0.1:${COMFY_PUBLISH_PORT:-8189}"
WHISPER_URL="http://127.0.0.1:${WHISPER_PUBLISH_PORT:-9000}"
PIPER_URL="http://127.0.0.1:${PIPER_PUBLISH_PORT:-9001}"
RERANK_URL="http://127.0.0.1:${GUFO_RERANK_PORT:-11540}"
EMBED_URL="http://127.0.0.1:${LLAMA_EMBEDDINGS_PORT:-11536}"
SIDECAR_URL="http://127.0.0.1:${SIDECAR_PORT:-9105}"
# Floor 5 seit 22.12. (User-Entscheidung): GPU-whisper-Vollast misst min ~5.4–6.0 GiB
# bei 100 % Jobs; 8 war eine Annahme aus der CPU-Whisper-Zeit. OOM-Frühwarnung bleibt.
MEM_FLOOR_GIB="${MIX_MIN_MEM_GIB:-5}"

fail=0; warn=0
ok()    { printf '  OK    %s\n' "$*"; }
warnl() { printf '  WARN  %s\n' "$*"; warn=$((warn+1)); }
failh() { printf '  FAIL  %s\n' "$*"; fail=$((fail+1)); }

probe() { # name url hard
  local name="$1" url="$2" hard="$3" code
  code=$(curl -s -o /dev/null -w '%{http_code}' --max-time 3 "$url" 2>/dev/null) || code=DOWN
  if [[ "$code" =~ ^(2|3) ]]; then
    ok "$name $url ($code)"
  elif [[ "$hard" == "hard" ]]; then
    failh "$name $url ($code) — required"
  else
    warnl "$name $url ($code) — optional"
  fi
}

echo "[preflight] endpoints:"
probe "llm    " "${LLM_URL}/v1/models" hard
probe "whisper" "${WHISPER_URL}/" hard
probe "comfy  " "${COMFY_URL}/system_stats" hard
probe "sidecar" "${SIDECAR_URL}/health" soft
probe "piper  " "${PIPER_URL}/" soft
probe "rerank " "${RERANK_URL}/v1/models" soft
probe "embed  " "${EMBED_URL}/v1/models" soft

echo "[preflight] whisper GPU:"
if ! command -v docker >/dev/null 2>&1; then
  warnl "kein docker — whisper-GPU nicht verifizierbar"
else
  wname=$(docker ps --format '{{.Names}}' 2>/dev/null | grep -i whisper | head -1 || true)
  if [[ -z "$wname" ]]; then
    failh "kein whisper-Container läuft"
  else
    # Log einmal puffern: pipefail + grep -q würde docker logs per SIGPIPE killen
    # und den Check falsch negativ machen.
    wlog=$(docker logs --tail 400 "$wname" 2>&1 || true)
    if grep -q "Vulkan0" <<<"$wlog"; then
      ok "whisper auf GPU (Vulkan0 im Log, Container $wname)"
    elif [[ "$ALLOW_CPU_WHISPER" == "1" ]]; then
      warnl "whisper auf CPU (--allow-cpu-whisper) — Zahlen nicht GPU-konsistent zum Page-Vergleich"
    else
      failh "whisper NICHT auf GPU (kein Vulkan0 im Log) — Vollast-Lauf will GPU-whisper;
         Fix: WHISPER_VULKAN=1 + Image neu bauen, oder --allow-cpu-whisper (nur Experiment)"
    fi
  fi
fi

echo "[preflight] host:"
mem_kb=$(awk '/^MemAvailable:/ {print $2}' /proc/meminfo 2>/dev/null || true)
if [[ -n "$mem_kb" ]]; then
  mem_gib=$(awk -v k="$mem_kb" 'BEGIN {printf "%.1f", k/1048576}')
  if awk -v m="$mem_gib" -v f="$MEM_FLOOR_GIB" 'BEGIN {exit !(m < f)}'; then
    failh "MemAvailable ${mem_gib} GiB < Floor ${MEM_FLOOR_GIB} GiB"
  else
    ok "MemAvailable ${mem_gib} GiB (Floor ${MEM_FLOOR_GIB})"
  fi
else
  warnl "MemAvailable nicht lesbar"
fi
gtt_found=0
for f in /sys/class/drm/card*/device/mem_info_gtt_used /sys/class/drm/card*/device/mem_info_gtt_total; do
  [[ -r "$f" ]] || continue
  gtt_found=1
  awk -v f="$f" '{printf "  INFO  %s = %.2f GiB\n", f, $1/1073741824}' "$f"
done
[[ "$gtt_found" == "1" ]] || warnl "GTT-sysfs nicht lesbar (Power/Temp kommt dann ohne Kontext)"

echo "[preflight] $fail hard-Fehler, $warn Warnungen"
[[ "$fail" == "0" ]] || exit 1
ok "bereit für die Vollast-Kette: tools/bench/mix/fullrun.sh"