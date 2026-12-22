#!/usr/bin/env bash
# Publish the stack dashboard + measured bench data to docs/ (GitHub Pages).
#
#   ./bench publish
#   tools/bench/publish-docs.sh
#
# Pages = Stack-Übersicht (Komponenten/RAM) + solo/vollast-Metrics + Beispiele.
# Die alten Vergleichs-Seiten (context/quality/capacity/scheduling/matrix/…)
# werden aus docs/ geräumt — es gibt nur noch den Stack-Dashboard.
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
SRC="$ROOT/output/bench"
DST="$ROOT/docs"

copy_if() {
  local from="$1" to="$2"
  if [[ -e "$from" ]]; then
    mkdir -p "$(dirname "$to")"
    cp -a "$from" "$to"
    echo "  + ${to#"$ROOT/"}"
  fi
}

echo "=== publish docs/ (GitHub Pages — Stack-Dashboard) ==="

# Hardware snapshot on the publish host (read-only probe)
if [[ -x "$ROOT/tools/bench/probe-host.sh" ]]; then
  "$ROOT/tools/bench/probe-host.sh" || true
fi

# Dashboard HTML
if [[ -x "$ROOT/tools/bench/build-index.sh" ]]; then
  "$ROOT/tools/bench/build-index.sh" || true
fi

# Stale comparison-suite pages aus docs/ räumen
rm -rf "$DST/capacity" "$DST/scheduling" "$DST/quality" "$DST/matrix" \
       "$DST/throughput" 2>/dev/null || true
rm -f "$DST/context.html" "$DST/quality.html" "$DST/ops.html" "$DST/planner.html" \
      "$DST/pages-index.html" "$DST/host.html" "$DST/chart.umd.min.js" \
      "$DST/index.md" 2>/dev/null || true

copy_if "$SRC/index.html" "$DST/index.html"
# host.json (Snapshot des Publish-Hosts) bleibt lokal — die Page zeigt die
# Referenz-Host-Zeile der Messwerte, nicht die Hardware des Publish-Rechners.
rm -f "$DST/host.json"
copy_if "$SRC/mix/latest/mix-summary.json" "$DST/mix/latest/mix-summary.json"
copy_if "$SRC/mix/dashboard-en.html" "$DST/bench-examples-en.html"
copy_if "$SRC/mix/dashboard-de.html" "$DST/bench-examples-de.html"
copy_if "$SRC/audio/latest/piper-summary.json" "$DST/audio/latest/piper-summary.json"
copy_if "$SRC/audio/latest/whisper-summary.json" "$DST/audio/latest/whisper-summary.json"
copy_if "$SRC/image/latest/image-summary.json" "$DST/image/latest/image-summary.json"

# Landing hint if dashboard missing (no data yet)
if [[ ! -f "$DST/index.html" ]]; then
  cat >"$DST/index.html" <<'HTML'
<!DOCTYPE html>
<html lang="en"><head><meta charset="utf-8"><title>strix-halo-llm</title></head>
<body>
<h1>strix-halo-llm</h1>
<p>No dashboard published yet. On the bench host run <code>./bench mix</code>,
then <code>./bench publish</code>.</p>
</body></html>
HTML
  echo "  + docs/index.html (placeholder)"
fi

if [[ ! -f "$DST/.nojekyll" ]]; then
  touch "$DST/.nojekyll"
  echo "  + docs/.nojekyll"
fi

cat >"$DST/README.md" <<'EOF'
# GitHub Pages — Strix Halo Stack-Dashboard

Statische Seite aus **gemessenen** Bench-Läufen:

- `index.html` — Stack-Übersicht (Komponenten, Gewichte, RAM/GTT), Solo- vs.
  Vollast-Metrics, Sequenz- vs. Parallel-Vergleich, **Live-Beispiele mit echtem
  Input/Output direkt auf der Seite (Audio abspielbar, Bilder sichtbar)**,
  Ops-Sektion (Messmethodik, nativ-vs-Docker, Debian/Ubuntu-Reproduzierbarkeit),
  Beispiel-Requests zum Nachbauen, Install-Quickstart —
  **EN als Default-Sprache, DE über den Language-Switcher oben**
- `bench-examples-en.html` / `bench-examples-de.html` — Live-Beispiele pro Service
  mit Input und Output (Audio abspielbar, Bilder sichtbar), je Sprache
- `mix/latest/mix-summary.json` · `audio/latest/*` · `image/latest/*` — Rohdaten
- `llama-pin.md` — llama.cpp-Build-Pin (nur RAG-Teil; Chat läuft über gufo)

Enable once per fork:

1. Repo **Settings → Pages → Build and deployment**
2. Source: **Deploy from a branch** (not "GitHub Actions")
3. Branch: `main` → folder **`/docs`** → Save

Site: https://<user>.github.io/<repo>/

```bash
./bench mix        # (auf dem Bench-Host) Messdaten erzeugen
./bench publish    # Dashboard bauen + nach docs/ kopieren
git add docs && git commit -m "docs: refresh stack dashboard" && git push
```
EOF

echo "✓ docs/ ready (Stack-Dashboard)"