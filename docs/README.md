# GitHub Pages — Strix Halo Stack-Dashboard

Statische Seite aus **gemessenen** Bench-Läufen:

- `index.html` — Stack-Übersicht (Komponenten, Gewichte, RAM/GTT), Solo- vs.
  Vollast-Metrics, mehrsprachige Beispiel-Anfragen, Install-Quickstart
- `mix/latest/mix-summary.json` · `audio/latest/*` · `image/latest/*` — Rohdaten
- `host.json` — Hardware-Snapshot des Publish-Hosts
- `llama-pin.md` — llama.cpp-Build-Pin (upstream master, Qwen4 mainline)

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
