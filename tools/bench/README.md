# Bench toolkit

**One CLI:** `./bench` — interactive menu, `./bench recipes` for the cheat sheet.

| Goal | Time | Command |
|------|------|---------|
| Health | seconds | `./bench smoke` |
| TTS latency / STT RTF | ~1 min | `./bench audio --engine piper,whisper` |
| Image s/Bild | ~5–15 min | `./bench image --engine comfyui [--cold] [--sizes …]` |
| **Simultaneous load** | ~15–90 min | `./bench mix [--quick]` — live stack (BYO): degradation + RAM/GTT/power/temp timeline |
| PP/TG | ~5–30 min | `./bench throughput --vulkan -m …` (`--list`, `--rocm`, `--cpu`, `--compare`) |
| INI refresh | seconds | `./bench sync-models` — scan `MODELS_DIR` → embeddings/extractor INIs |
| Dashboard | seconds | `./bench index && ./bench publish` → `docs/` |
| Host snapshot | seconds | `./bench probe-host` → `host.json` |

## Layout

```
tools/bench/
  smoke.sh  audio/  image/  throughput/  mix/    # suites
  lib/engines/*.sh                               # lifecycle adapters (prepare/cleanup/base_url)
  lib/{paths,lifecycle,http_openai,engine,python,stack_pages}.sh|py
  examples.py                                    # verifiable live examples (input+output per service)
  publish-docs.sh  build-index.sh  probe-host.sh
```

## Mix (simultaneous)

`./bench mix` runs fixed job lists per phase (chat streaming, image gen, whisper
STT, piper TTS, optional rerank/embeddings/vision) against the **live** stack
(nothing is started or stopped), samples MemAvailable/GTT/load/power/thermal at
1 Hz (`timeline.csv`), computes per-service **degradation %** against the
sequential baselines and writes `summary.md` + verdict (PASS/WARN/FAIL against
`MIX_MIN_MEM_GIB`, fail-rate, degradation limits). Required services must be up
(it fails fast with hints); rerank/embed/vision are optional extras in `full`.

Full-load chain: `tools/bench/mix/fullrun.sh` = read-only preflight
(`preflight.sh`) → `--phases llm,audio,llm-image` → `--phases full` →
`merge_mix.py` (merged summary, verdict recomputed under the current policy).
Details and the reference-host result: [`mix/FULLLOAD.md`](mix/FULLLOAD.md).

## Verifiable examples

```bash
python3 tools/bench/examples.py --lang en --out output/bench/examples-en
python3 tools/bench/examples.py --lang de --only llm,tts
```

Stores input+output per service (text, WAV, PNG) — the source of the dashboard's
example section, so every claim on the page can be re-checked against real
request/response payloads.

## Env / knobs

| Env | Meaning |
|-----|---------|
| `MIX_MIN_MEM_GIB` (default 5) | MemAvailable floor for the verdict |
| `MIX_WARN_DEGRADE_PCT` (default 30) | degradation warn threshold |
| `MIX_N_CHAT` / `MIX_N_IMAGE` / … | jobs per service |
| `WHISPER_VULKAN` / `WHISPER_DEVICE` | STT backend (GPU default) |
| `SIDECAR_PORT` (9105) | power/thermal sampler for the mix timeline |
| `MODELS_ROOT` / `MODELS_DIR` / `TTS_MODELS` / `STT_MODELS` | weights |

After runs: `./bench index && ./bench publish`, then commit `docs/`.
Comparability across machines: `host.json` from `./bench probe-host` (GPU, RAM,
backend, llama.cpp pin) — numbers from a Halo box are not "your" results.

**Removed suites:** `matrix` / `capacity` / `sched` / `quality` are gone.
What remains: `mix` (simultaneous load), `throughput` (PP/TG), `audio`, `image`.
Nice-to-haves: [`ROADMAP.md`](ROADMAP.md).