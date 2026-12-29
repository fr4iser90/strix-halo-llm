#!/usr/bin/env bash
# stack-control install (systemd) — HTTP-Control-Plane für den Repo-Stack.
# Rendert /etc/strix-halo-llm/control.env (Token generieren) + die Unit
# stack-control.service, enables und startet sie. Muster: engines/gufo/install/.
#
# Usage:
#   control/install/install.sh                 # installieren + starten (:9110)
#   control/install/install.sh --no-start      # nur installieren + enablen
#   control/install/install.sh --port 9111 --bind 192.0.2.10
#   control/install/install.sh --force-env     # bestehende control.env überschreiben (NEUES Token)
#   sudo control/install/install.sh --uninstall
#
# Läuft als normaler User (re-exec't mit sudo für /etc). Auf NixOS bleiben
# Units in /etc/systemd/system erhalten, sind aber nicht deklarativ.
set -euo pipefail

HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
SCRIPT="$(readlink -f "$0")"
ROOT="$(cd "$HERE/../.." && pwd)"
ENV_DIR=/etc/strix-halo-llm
ENV_FILE=$ENV_DIR/control.env
UNIT=stack-control.service
UNITS_DIR=/etc/systemd/system
START=1
UNINSTALL=0
FORCE_ENV=0
PORT=9110
BIND=0.0.0.0

die() { printf 'error: %s\n' "$*" >&2; exit 1; }
warn() { printf 'warn: %s\n' "$*" >&2; }

while [[ $# -gt 0 ]]; do
  case "$1" in
    --port) PORT="${2:?}"; shift 2 ;;
    --bind) BIND="${2:?}"; shift 2 ;;
    --no-start) START=0; shift ;;
    --force-env) FORCE_ENV=1; shift ;;
    --uninstall) UNINSTALL=1; shift ;;
    -h|--help) sed -n '2,17p' "$SCRIPT"; exit 0 ;;
    *) die "unbekannte Option: $1 (--help)" ;;
  esac
done

RUN_USER="${SUDO_USER:-$(id -un)}"
[[ "$RUN_USER" == "root" ]] && die "als normaler User aufrufen (Script re-exec't mit sudo)"

if [[ $EUID -ne 0 ]]; then
  command -v sudo >/dev/null 2>&1 || die "brauche root für /etc/systemd/system — sudo fehlt?"
  exec sudo -E bash "$SCRIPT" "$@"
fi

# --- Uninstall ---------------------------------------------------------------
if [[ $UNINSTALL -eq 1 ]]; then
  systemctl disable --now "$UNIT" 2>/dev/null || true
  rm -f "$UNITS_DIR/$UNIT"
  systemctl daemon-reload
  echo "$UNIT entfernt. Env-File bleibt unter $ENV_FILE (Token dort drehen: --force-env)."
  exit 0
fi

# --- Python ------------------------------------------------------------------
# Unter sudo -E bleibt PATH des aufrufenden Users erhalten. Caveat NixOS:
# Non-Interactive-SSH findet oft KEIN python3 (auch nicht in
# /run/current-system/sw/bin) — gleiche Fallback-Kette wie
# tools/bench/lib/python.sh: command -v → nix-store-Glob → Abbruch mit Hinweis.
PYTHON="$(command -v python3 || command -v python || true)"
if [[ -z "$PYTHON" ]]; then
  for c in /nix/store/*-python3-*/bin/python3*; do
    [[ -x "$c" ]] && { PYTHON="$c"; break; }
  done
fi
[[ -n "$PYTHON" ]] || die "python3 nicht gefunden — nix-shell -p python3 einmal interaktiv ausführen (cached den Store-Pfad) oder PYTHON per PATH bereitstellen"
"$PYTHON" -c 'import sys; assert sys.version_info >= (3, 9)' || die "$PYTHON ist < 3.9"
echo "python: $PYTHON"

# --- Env-File ------------------------------------------------------------------
esc() { local v="$1"; v=${v//\\/\\\\}; v=${v//&/\\&}; v=${v//|/\\|}; printf '%s' "$v"; }
mkdir -p "$ENV_DIR"
if [[ -f "$ENV_FILE" && $FORCE_ENV -eq 0 ]]; then
  warn "$ENV_FILE existiert — behalten (--force-env zum Überschreiben + neues Token)"
else
  TOKEN="$(openssl rand -hex 32 2>/dev/null || head -c 32 /dev/urandom | od -An -tx1 | tr -d ' \n')"
  [[ -n "$TOKEN" ]] || die "Token-Generierung fehlgeschlagen"
  sed -e "s|@TOKEN@|$(esc "$TOKEN")|g" \
      -e "s|@PORT@|$(esc "$PORT")|g" \
      -e "s|@BIND@|$(esc "$BIND")|g" \
      "$HERE/control.env.template" > "$ENV_FILE"
  chmod 600 "$ENV_FILE"
  echo "geschrieben: $ENV_FILE (chmod 600 — Token wird NICHT hier ausgegeben)"
fi

# --- Unit ------------------------------------------------------------------------
sed -e "s|@PYTHON@|$(esc "$PYTHON")|g" \
    -e "s|@ROOT@|$(esc "$ROOT")|g" \
    "$HERE/systemd/stack-control.service.template" > "$UNITS_DIR/$UNIT"
chmod 644 "$UNITS_DIR/$UNIT"
systemctl daemon-reload
systemctl enable "$UNIT" >/dev/null 2>&1 && echo "enabled: $UNIT"

# --- Start ------------------------------------------------------------------------
if [[ $START -eq 0 ]]; then
  echo "nicht gestartet (--no-start)"
  exit 0
fi
if ss -ltn "sport = :$PORT" 2>/dev/null | grep -q LISTEN; then
  warn "Port $PORT belegt — $UNIT NICHT gestartet. Erst den Belegter stoppen, dann: systemctl start $UNIT"
  exit 0
fi
systemctl start "$UNIT" || { warn "$UNIT start fehlgeschlagen — journalctl -u $UNIT -n 50"; exit 0; }

bound=0
for _ in $(seq 1 15); do
  if ss -ltn "sport = :$PORT" 2>/dev/null | grep -q LISTEN; then bound=1; break; fi
  sleep 1
done
if [[ $bound -eq 1 ]]; then
  cat <<EOF

Fertig. Check (Token lesen, nicht paste-n):
  TOKEN=\$(sudo sed -n 's/^CONTROL_TOKEN=//p' $ENV_FILE)
  curl -fsS http://127.0.0.1:$PORT/health -H "Authorization: Bearer \$TOKEN"
  curl -fsS http://127.0.0.1:$PORT/services -H "Authorization: Bearer \$TOKEN"
Negativ-Tests (das Gate):
  curl -s -o /dev/null -w '%{http_code}\\n' http://127.0.0.1:$PORT/services          # → 401
  curl -s -o /dev/null -w '%{http_code}\\n' http://127.0.0.1:$PORT/services/nope/start -H "Authorization: Bearer \$TOKEN"   # → 404
EOF
else
  warn "stack-control nicht erreichbar auf :$PORT — journalctl -u $UNIT -f"
fi