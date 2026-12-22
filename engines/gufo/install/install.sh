#!/usr/bin/env bash
# Native gufo install (systemd) — für Hosts, auf denen gufo aus einem Nix-Build
# oder apt-Paket NATIV läuft (Container-Path: engines/gufo/compose.yaml +
# Dockerfile). Rendert Unit-Templates + /etc/strix-halo-llm/gufo.env, enables
# und startet die Services.
#
# Usage:
#   engines/gufo/install/install.sh                    # llm + rerank, Auto-Detect
#   engines/gufo/install/install.sh --enable llm,rerank,asr,tts,image
#   engines/gufo/install/install.sh --bin /pfad/zum/gufo --models-root ~/data/models --cache-dir ~/cache/gufo
#   engines/gufo/install/install.sh --no-start         # nur installieren + enablen
#   engines/gufo/install/install.sh --force-env        # bestehende gufo.env überschreiben
#   sudo engines/gufo/install/install.sh --uninstall   # Units entfernen (Env-File bleibt)
#
# Läuft als normaler User (re-exec't mit sudo für /etc). Auf NixOS bleiben
# Units in /etc/systemd/system erhalten, sind aber nicht deklarativ — wer es
# deklarativ will, portablet die Units in ein NixOS-Modul (systemd.services).
set -euo pipefail

HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
SCRIPT="$(readlink -f "$0")"
ENV_DIR=/etc/strix-halo-llm
ENV_FILE=$ENV_DIR/gufo.env
UNITS_DIR=/etc/systemd/system
ALL_UNITS=(llm rerank asr tts image)
ENABLE=(llm rerank)
START=1
UNINSTALL=0
FORCE_ENV=0
BIN=""
MODELS_ROOT=""
CACHE_DIR=""

die() { printf 'error: %s\n' "$*" >&2; exit 1; }
warn() { printf 'warn: %s\n' "$*" >&2; }

while [[ $# -gt 0 ]]; do
  case "$1" in
    --enable) ENABLE=(); IFS=',' read -ra ENABLE <<< "${2:?--enable braucht Liste}"; shift 2 ;;
    --bin) BIN="${2:?}"; shift 2 ;;
    --models-root) MODELS_ROOT="${2:?}"; shift 2 ;;
    --cache-dir) CACHE_DIR="${2:?}"; shift 2 ;;
    --no-start) START=0; shift ;;
    --force-env) FORCE_ENV=1; shift ;;
    --uninstall) UNINSTALL=1; shift ;;
    -h|--help) sed -n '2,17p' "$SCRIPT"; exit 0 ;;
    *) die "unbekannte Option: $1 (──help)" ;;
  esac
done

for u in "${ENABLE[@]}"; do
  [[ " ${ALL_UNITS[*]} " == *" $u "* ]] || die "unbekannte Unit in --enable: $u"
done

# Ziel-User: bei sudo-Aufruf der originale User (SUDO_USER), nicht root.
RUN_USER="${SUDO_USER:-$(id -un)}"
[[ "$RUN_USER" == "root" ]] && die "als normaler User aufrufen (Script re-exec't mit sudo)"
RUN_HOME="$(getent passwd "$RUN_USER" | cut -d: -f6)"
RUN_GROUP="$(id -gn "$RUN_USER")"

if [[ $EUID -ne 0 ]]; then
  command -v sudo >/dev/null 2>&1 || die "brauche root für /etc/systemd/system — sudo fehlt?"
  exec sudo -E bash "$SCRIPT" "$@"
fi

# --- Uninstall -------------------------------------------------------------
if [[ $UNINSTALL -eq 1 ]]; then
  for u in "${ALL_UNITS[@]}"; do
    systemctl disable --now "gufo-$u.service" 2>/dev/null || true
    rm -f "$UNITS_DIR/gufo-$u.service"
  done
  systemctl daemon-reload
  echo "gufo-Units entfernt. Env-File bleibt unter $ENV_FILE (--force-env beim Re-Install ignoriert es nicht)."
  exit 0
fi

# --- Pfade / Binär ------------------------------------------------------------
if [[ -z "$BIN" ]]; then
  for c in "$RUN_HOME/Documents/gufo/result/bin/gufo" "$(command -v gufo 2>/dev/null || true)"; do
    if [[ -n "$c" && -x "$c" ]]; then BIN="$c"; break; fi
  done
fi
[[ -n "$BIN" && -x "$BIN" ]] || die "gufo-Binary nicht gefunden — --bin /pfad/zum/gufo angeben"
"$BIN" --version >/dev/null 2>&1 || warn "$BIN --version fehlgeschlagen — Binary trotzdem übernehmen"
# Qwen4/qwen4exp braucht Build ≥ 1f7792b:
if "$BIN" --version 2>&1 | grep -q "qwen4_35b_a3b"; then :; else
  warn "$BIN kennt qwen4_35b_a3b nicht — Qwen4 braucht gufo ≥ 1f7792b (neuer bauen: nix build; s. engines/gufo/README.md)"
fi

[[ -n "$MODELS_ROOT" ]] || MODELS_ROOT="$RUN_HOME/data/models"
[[ -d "$MODELS_ROOT" ]] || warn "Models-Root $MODELS_ROOT fehlt — Gewichte nachlegen (MODELS.md) oder --models-root"
[[ -n "$CACHE_DIR" ]] || CACHE_DIR="$RUN_HOME/cache/gufo"
mkdir -p "$CACHE_DIR" && chown "$RUN_USER:$RUN_GROUP" "$CACHE_DIR"

# --- Env-File -------------------------------------------------------------------
esc() { local v="$1"; v=${v//\\/\\\\}; v=${v//&/\\&}; v=${v//|/\\|}; printf '%s' "$v"; }
mkdir -p "$ENV_DIR"
if [[ -f "$ENV_FILE" && $FORCE_ENV -eq 0 ]]; then
  warn "$ENV_FILE existiert — behalten (--force-env zum Überschreiben)"
else
  sed -e "s|@BIN@|$(esc "$BIN")|g" \
      -e "s|@MODELS_ROOT@|$(esc "$MODELS_ROOT")|g" \
      -e "s|@CACHE_DIR@|$(esc "$CACHE_DIR")|g" \
      "$HERE/gufo.env.template" > "$ENV_FILE"
  chmod 644 "$ENV_FILE"
  echo "geschrieben: $ENV_FILE"
fi

# --- Units ------------------------------------------------------------------------
for g in video render; do
  getent group "$g" >/dev/null || warn "Gruppe $g existiert nicht — SupplementaryGroups in den Units ggf. anpassen"
done
if ! id -nG "$RUN_USER" | tr ' ' '\n' | grep -qx video || ! id -nG "$RUN_USER" | tr ' ' '\n' | grep -qx render; then
  warn "$RUN_USER fehlt ggf. video/render: sudo usermod -aG video,render $RUN_USER (dann neu einloggen)"
fi

for u in "${ENABLE[@]}"; do
  sed -e "s|@USER@|$(esc "$RUN_USER")|g" \
      -e "s|@GROUP@|$(esc "$RUN_GROUP")|g" \
      -e "s|@HOME@|$(esc "$RUN_HOME")|g" \
      "$HERE/systemd/gufo-$u.service.template" > "$UNITS_DIR/gufo-$u.service"
  chmod 644 "$UNITS_DIR/gufo-$u.service"
done
systemctl daemon-reload
for u in "${ENABLE[@]}"; do systemctl enable "gufo-$u.service" >/dev/null 2>&1 && echo "enabled: gufo-$u.service"; done

# --- Start ----------------------------------------------------------------------------
# shellcheck disable=SC1090
set -a; . "$ENV_FILE"; set +a
declare -A UNIT_PORT=(
  [llm]="${GUFO_PORT:-8080}"
  [rerank]="${GUFO_RERANK_PORT:-11540}"
  [asr]="${GUFO_ASR_PORT:-8091}"
  [tts]="${GUFO_TTS_PORT:-8092}"
  [image]="${GUFO_IMAGE_PORT:-8090}"
)
for u in "${ENABLE[@]}"; do
  port="${UNIT_PORT[$u]}"
  if [[ $START -eq 0 ]]; then
    echo "nicht gestartet (--no-start): gufo-$u"
    continue
  fi
  if ss -ltn "sport = :$port" 2>/dev/null | grep -q LISTEN; then
    warn "Port $port belegt — gufo-$u NICHT gestartet. Läuft gufo detached? Dann erst stoppen (z. B. pkill -f 'gufo serve') und danach: systemctl start gufo-$u"
    continue
  fi
  systemctl start "gufo-$u.service" || { warn "gufo-$u start fehlgeschlagen — journalctl -u gufo-$u -n 50"; continue; }
  # Port-Bind abwarten (Modell-Load läuft danach weiter; /ready flippt auf 200).
  bound=0
  for _ in $(seq 1 30); do
    if ss -ltn "sport = :$port" 2>/dev/null | grep -q LISTEN; then bound=1; break; fi
    sleep 1
  done
  if [[ $bound -eq 1 ]] && systemctl is-active --quiet "gufo-$u.service"; then
    echo "started: gufo-$u.service (:$port) — Load dauert Minuten, /ready erst später 200"
  else
    warn "gufo-$u nicht erreichbar auf :$port — journalctl -u gufo-$u -f"
  fi
done

cat <<EOF

Fertig. Check:
  curl -fsS http://127.0.0.1:${UNIT_PORT[llm]}/ready && echo ok     # 503 = noch am Loaden
  journalctl -u gufo-llm -f                                          # Log
  ./bench smoke gufo                                                 # Repo-Smoke
Nur zur Info: dieses Repo bootet gufo auch per Docker (engines/gufo/compose.yaml) —
./stack up gufo überspringt compose, wenn :8080 bereits antwortet (native wins).
EOF