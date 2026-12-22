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
   **auf GPU** (Vulkan0 im Container-Log), MemAvailable-Floor 8 GiB, GTT-INFO.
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

## Erwartungswerte (Baseline = altes CPU-Whisper-Paar + Solo-Messungen)

| Metrik | alt (CPU-whisper) | neu erwartet | Anmerkung |
|---|---|---|---|
| Chat solo | 47.9 tok/s · TTFT 0.054 s | ~gleich | GPU-whisper affects nur Audio-Phasen |
| STT solo RTF | 3.08 (CPU) | **~0.2 (GPU)** | gemessen 22.12.; der ganze Punkt des neuen Paares |
| TTS solo wall | 1.18 s | ~gleich | piper bleibt CPU |
| llm-image: Chat TTFT | +222 % | ähnlich | Phase ist per Design parallel → WARN-Schwelle (30 %) inherent |
| **Vollast: Chat tok/s** | 13.15 (−72.6 %) | **≤ 13.15** | GPU-STT contendet mit Decode — DIE Messung |
| Vollast: STT RTF | 2.74 (CPU) | **0.3–1.5 (Annahme)** | GPU-STT unter Last: contention gegen Decode+Bild; offen = Ziel |
| GTT peak | 90.74 GiB | **~94 GiB** | +3.1 GB whisper-GPU; Pool ~120 GiB → Kopf ok |
| MemAvailable min | 11.53 GiB | ~gleich | whisper nutzt GTT-Pool, nicht System-RAM |
| Temp max | 104 °C | ~gleich | APU bleibt heiß |
| Verdict full | PASS (46/46) | PASS erwartet | wenn 0 Errors + Mem-Floor |

## Watch-Items während des Laufs

- whisper-Log muss „Vulkan0" zeigen (preflight prüft das vorab).
- Wenn MemAvailable unter 8 GiB fällt → FAIL (Floor wie `MIX_MIN_MEM_GIB`).
- Slot-CSV (`slots-fullrun-*.csv`): Alltags-Traffic mischt mit (wie letztes Mal
  76 % der Laufzeit 1/4 Slots belegt) — bei Vergleich mit alter Kette mitdenken.

## Nach dem Lauf

- Zahlen in Page/Dashboards integrieren (seq-vs-full GPU-konsistent, Ops-Sektion).
- Merge-Signatur beachten: `llm_tok_s_degrade_pct` folgt der mix_run-Konvention
  (Ausfall = **positiv** = degrade); das manuelle Merge vom 22.12. hatte das
  Vorzeichen verdreht (grün statt rot) — `merge_mix.py` korrigiert das.