# Vollast-Lauf — Vorbereitet 2026-12-22

## Warum ein neuer Lauf?

Seit dem Referenz-Paar vom 22.12. (`163042Z` seq + `163518Z` full) läuft whisper
**auf der GPU** (Default umgestellt, gemessen RTF 0.21 GPU vs 4.54 CPU). Das alte
Paar hat sequentiell noch CPU-whisper gemessen → STT-Baseline und -Degradation
sind nicht GPU-konsistent. Der neue Lauf liefert ein Paar, das die Page im
GPU-Zeitalter vergleicht — und beantwortet die eigentliche Frage:

**Was kostet whisper-GPU dem Chat-Decode / der Bildgenerierung unter Parallel-Last?**

## Kette (`fullrun.sh`)

1. **Pre-Flight** (`preflight.sh`, read-only): Endpoints hart/weich, whisper
   **auf GPU** (Vulkan0 im Container-Log), MemAvailable-Floor 5 GiB, GTT-INFO.
   Bei Hard-Fehler: Abbruch, kein Lauf.
2. **Run 1 — sequentiell:** `./bench mix --phases llm,audio,llm-image`
   (Chat-Baseline, Audio-Baseline, Chat+Bild parallel).
3. **Run 2 — Vollast:** `./bench mix --phases full` (alles parallel, 46 Jobs).
4. **Merge:** `merge_mix.py` → `output/bench/mix/latest/mix-summary.json`
   (seq+full-Phasen, Degradation gegen seq-Baselines, aggregierte Ressourcen,
   Provenance `runs[]`).
5. Parallel läuft der **Slot-Sampler** (1 Hz CSV, wie bei der Referenz-Kette).

BYO: der Live-Stack läuft weiter; nichts wird gestartet/gestoppt.

## Start (auf Jarvis — den Lauf startet der User)

```bash
cd ~/Documents/Git/strix-halo-llm
tools/bench/mix/preflight.sh    # nur prüfen, ohne Lauf
tools/bench/mix/fullrun.sh      # Kette komplett (~10–15 min)
# oder im Hintergrund: nohup tools/bench/mix/fullrun.sh > fullrun.log 2>&1 &
```

Danach auf dem Gaming-PC: `rsync -a Jarvis@…:output/bench/mix/ output/bench/mix/`
→ `./bench publish`.

## Ergebnis der Messung 22.12. (GPU-whisper)

Paar: seq `20261222T195134Z` + full `20261222T195620Z` (clean; ein erster
Anlauf war durch comfyui-Queue-Rückstände aus einem abgebrochenen Vorlauf
kontaminiert und wurde verworfen).

| Metrik | seq | full | alt (CPU-whisper, full) |
|---|---|---|---|
| Chat tok/s | 44.2 | **32.65** (−26 %) | 13.15 (−73 %) |
| Chat TTFT | 0.054 s | 0.077 s (+42.6 %) | 0.097 s |
| STT RTF | 0.257 | **0.19** | 2.74 |
| TTS wall | 1.0 s | 1.08 s (+8 %) | 1.35 s |
| Image | 36.5 s | 38.5 s | ~36 s |
| Jobs | 55/55 | 46/46 | 101/101 |
| MemAvailable min | 5.97 GiB | 5.38 GiB | 11.5–12.2 GiB |
| GTT peak | 101.2 GiB | 101.2 GiB | 90.7 GiB |
| Temp / Power max | 101 °C / 104.7 W | 100 °C / 106.5 W | 104 °C / 101.9 W |

**Befund:** whisper-GPU contendet unter Vollast NICHT mit dem Chat-Decode —
im Gegenteil: CPU-whisper lastete früher stark auf dem Stack (alt: 13.15 tok/s
unter Vollast), GPU-whisper hält den Chat bei 32.65 tok/s (−26 % ggü. solo).
Die eigentliche Engstelle ist System-RAM: GTT peak 101/120 GiB (idle 80 +
whisper 3.1 + comfyui-Diffusion ~18) drückt MemAvailable auf ~5.4–6.0 GiB.
Der alte 8-GiB-Floor (Annahme aus der CPU-Whisper-Zeit) wurde gerissen →
**User-Entscheidung: Floor 5** (OOM-Frühwarnung bleibt; 100 % Jobs überstanden
es; Knappheit dokumentiert auf der Page).

Verdict merged: **WARN** — full-TTFT +42.6 % (> 30 %-Limit; absolut nur +23 ms),
0 Fehler. seq-Lauf unter Floor 5: PASS (llm-image-Degradation nur +1.9 %/−14.9 %).

## Watch-Items während des Laufs

- whisper-Log muss „Vulkan0" zeigen (preflight prüft das vorab).
- Wenn MemAvailable unter 5 GiB fällt → FAIL (Floor wie `MIX_MIN_MEM_GIB`).
- Slot-CSV (`slots-fullrun-*.csv`): Alltags-Traffic mischt mit (wie letztes Mal
  76 % der Laufzeit 1/4 Slots belegt) — bei Vergleich mit alter Kette mitdenken.

## Nach dem Lauf

- Zahlen in Page/Dashboards integrieren (seq-vs-full GPU-konsistent, Ops-Sektion).
- Merge-Signatur beachten: `llm_tok_s_degrade_pct` folgt der mix_run-Konvention
  (Ausfall = **positiv** = degrade); das manuelle Merge vom 22.12. hatte das
  Vorzeichen verdreht (grün statt rot) — `merge_mix.py` korrigiert das.