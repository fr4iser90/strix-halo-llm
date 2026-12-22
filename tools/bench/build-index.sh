#!/usr/bin/env bash
# Build the GitHub Pages dashboard (docs/ source) from output/bench/.
# Der Kern liegt in tools/bench/lib/stack_pages.py (Stack-Übersicht,
# solo-vs-Vollast-Metrics, mehrsprachige Beispiele).
#
#   ./bench index
#   tools/bench/build-index.sh
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
OUT="$ROOT/output/bench/index.html"

PY="${PYTHON:-python3}"
command -v "$PY" >/dev/null 2>&1 || {
  echo "error: python3 not found" >&2
  exit 1
}

mkdir -p "$(dirname "$OUT")"
exec "$PY" "$ROOT/tools/bench/lib/stack_pages.py" --out "$OUT"