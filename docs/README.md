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
