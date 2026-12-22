#!/usr/bin/env bash
# Vollast-Kette auf dem Referenz-Host: Pre-Flight → seq-Lauf → full-Lauf → Merge.
#
#   tools/bench/mix/fullrun.sh [--quick]
#
# Läufe (identisch zur Referenz-Kette vom 22.12., jetzt GPU-konsistent):
#   Run 1: ./bench mix --phases llm,audio,llm-image   (sequentielle Baselines)
#   Run 2: ./bench mix --phases full                  (Vollast)
#   Merge: merge_mix.py → output/bench/mix/latest/mix-summary.json
#          (seq+full-Phasen, Degradation gegen seq-Baselines, aggregated resources)
#
# BYO: der Live-Stack läuft unverändert weiter; nichts wird gestartet/gestoppt.
# Ein Slot-Sampler (1 Hz, CSV) läuft parallel mit (wie bei der Referenz-Kette).
#
# Danach (auf dem Gaming-PC, nicht hier): Ergebnisse rsyncen, Page bauen, publish.
set -uo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../../.." && pwd)"
if [[ -f "$ROOT/.env" ]]; then
  set -a
  # shellcheck disable=SC1091
  source "$ROOT/.env"
  set +a
fi
# shellcheck source=../lib/python.sh
source "$ROOT/tools/bench/lib/python.sh"

OUT_ROOT="${BENCH_OUT:-$ROOT/output/bench/mix}"
MIX="$ROOT/tools/bench/mix/run.sh"
die() { printf '[fullrun] error: %s\n' "$*" >&2; exit 1; }
log() { printf '[fullrun] %s\n' "$*"; }

QUICK=""
[[ "${1:-}" == "--quick" ]] && QUICK="--quick"

# ── 0) Pre-Flight (hart) ─────────────────────────────────────────────────
bash "$ROOT/tools/bench/mix/preflight.sh" || die "Pre-Flight fehlgeschlagen — erst Stack prüfen."

# ── Slot-Sampler parallel (optional) ────────────────────────────────────
SAMPLER_PID=""
SAMPLER_CSV="$OUT_ROOT/slots-fullrun-$(date -u +%Y%m%dT%H%M%SZ).csv"
if bench_find_python >/dev/null 2>&1; then
  bench_python "$ROOT/tools/bench/mix/slot_sampler.py" "$SAMPLER_CSV" 1 3600 >/dev/null 2>&1 &
  SAMPLER_PID=$!
  log "slot-sampler → $SAMPLER_CSV (pid $SAMPLER_PID)"
  trap '[ -n "$SAMPLER_PID" ] && kill "$SAMPLER_PID" 2>/dev/null || true' EXIT
else
  log "WARN: slot-sampler nicht startbar (kein python?) — Lauf läuft trotzdem."
fi
sleep 1

new_dir() { # newest stamp-dir (full path) not in $1 (newline list of full paths)
  local before="$1" d
  while IFS= read -r d; do
    if [[ -n "$before" ]] && grep -qxF "$d" <<<"$before"; then continue; fi
    printf '%s\n' "$d"
    return 0
  done < <(ls -1dt "$OUT_ROOT"/2026* 2>/dev/null)
  return 1
}

mkdir -p "$OUT_ROOT"
before=$(ls -1d "$OUT_ROOT"/2026* 2>/dev/null || true)

# ── 1) seq-Lauf ──────────────────────────────────────────────────────────
log "Run 1/2: sequentielle Baselines (llm,audio,llm-image) $QUICK"
"$MIX" --phases llm,audio,llm-image $QUICK || die "seq-Lauf fehlgeschlagen (FAIL) — Abbruch, kein full-Lauf."
SEQ_DIR=$(new_dir "$before") || die "kein neues Run-Verzeichnis nach seq-Lauf gefunden"
before=$(ls -1d "$OUT_ROOT"/2026* 2>/dev/null || true)
log "seq  → $SEQ_DIR"

# ── 2) full-Lauf ─────────────────────────────────────────────────────────
log "Run 2/2: Vollast (full) $QUICK"
"$MIX" --phases full $QUICK || die "full-Lauf fehlgeschlagen (FAIL) — Merge übersprungen."
FULL_DIR=$(new_dir "$before") || die "kein neues Run-Verzeichnis nach full-Lauf gefunden"
[[ "$FULL_DIR" != "$SEQ_DIR" ]] || die "full-Lauf-Dir == seq-Lauf-Dir — Logikfehler"
log "full → $FULL_DIR"

# ── 3) Merge → latest/mix-summary.json ───────────────────────────────────
log "merge: $SEQ_DIR + $FULL_DIR → latest/mix-summary.json"
bench_python "$ROOT/tools/bench/mix/merge_mix.py" \
  "$SEQ_DIR/summary.json" "$FULL_DIR/summary.json" || die "Merge fehlgeschlagen"

[ -n "$SAMPLER_PID" ] && { kill "$SAMPLER_PID" 2>/dev/null || true; SAMPLER_PID=""; }

log ""
log "Kette fertig. Nächste Schritte (auf dem Gaming-PC):"
log "  rsync -a Jarvis@192.168.178.25:$ROOT/output/bench/mix/ $ROOT/output/bench/mix/"
log "  ./bench publish   # Page neu bauen (seq+full jetzt GPU-konsistent)"