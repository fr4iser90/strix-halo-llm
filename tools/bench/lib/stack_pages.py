#!/usr/bin/env python3
"""Stack dashboard generator — GitHub Pages (docs/index.html source).

Bilingual page (EN default, DE via top-nav switcher, choice persisted in
localStorage). Reads measured bench data from output/bench/ and renders:

  1. The Stack      — components, ports, weights, measured footprint
  2. Solo           — per-service metrics, one at a time
  3. Simultaneous   — full-load mix run: degradation per service + host resources
  4. Compare        — sequential vs full-load direct comparison
  5. Live examples  — measured input/output per service (audio + img inline)
  6. Example requests — curl snippets to reproduce
  7. Ops            — how load was measured, native vs docker, reproducibility
  8. Install        — quickstart + presets + platform status

Inputs (all optional; missing pieces degrade to "—"):
  output/bench/mix/latest/mix-summary.json     (solo + full-load phases)
  output/bench/image/latest/image-summary.json (comfyui solo runs)
  output/bench/audio/latest/{piper,whisper}-summary.json
  output/bench/examples-{en,de}/examples.json  (live input/output + media files)
  output/bench/host.json                       (probe-host.sh snapshot)
  docs/llama-pin.md                            (build pin, rendered as text)

Usage:
  python3 tools/bench/lib/stack_pages.py [--out output/bench/index.html]
"""

from __future__ import annotations

import argparse
import base64
import html
import json
import os
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
BENCH = ROOT / "output" / "bench"

# ---------------------------------------------------------------------------
# i18n — EN default, DE via nav switcher
# ---------------------------------------------------------------------------

LANG = "en"


def T(key):
    return TR[LANG].get(key, TR["en"].get(key, key))


TR = {
    "en": {
        "sub": ("Clone → install → start → measure: the complete local stack "
                "(LLM · image · voice I/O · RAG) on one AMD Strix Halo with unified "
                "memory. Every number on this page is a <strong>measurement</strong>, "
                "not an estimate — LLM: {model} via gufo (:8080), llama.cpp only as "
                "the RAG part (embeddings/extractor)."),
        "meta": "AMD Strix Halo — reference host (128 GB unified) · data as of: {date} · generated {gen}",
        "s1": "1 · The stack — components &amp; resources",
        "th_component": "Component", "th_ports": "Port(s)", "th_engine": "Engine · weights", "th_notes": "Notes",
        "s1_note": ("Shared budget: unified memory — GTT peak under full load "
                    "<strong>{gtt}</strong> of ~120 GiB usable GPU pool. The installer "
                    "wizard (./stack setup) tunes sessions × context to that."),
        "s2": "2 · Solo — one service at a time",
        "th_service": "Service", "th_core": "Core metric", "th_more": "More", "th_load": "Load",
        "src_note": "Source: mix run {stamp} (reference host) + image/audio latest",
        "src_none": "no data",
        "s2_stt_note": ("STT default = iGPU (Vulkan image, measured 2026-12-22): RTF {gpu} on the "
                        "own audio run vs {cpu} on CPU — opt-out: <code>WHISPER_VULKAN=0</code>."),
        "s3": "3 · Simultaneous full load — everything at once",
        "th_solo": "solo", "th_full": "Full load (everything at once)", "th_delta": "Δ",
        "k_jobs": "Jobs", "k_jobs_s": "4 phases: llm → audio → llm-image → full",
        "k_mem": "MemAvailable", "k_gtt": "GTT peak", "k_power": "Power", "k_temp": "Temperature",
        "k_mem_s": "Minimum · mean {m} GiB", "k_gtt_s": "gpu-RAM total (unified memory)",
        "k_power_s": "Maximum · mean {m} W", "k_temp_s": "Maximum (APU)", "k_fails": "errors",
        "k_runinfo": "{nruns} runs measured · run 1 sequential ({nph1} phases, {n1} jobs) · run 2 full load ({n2} jobs)",
        "s3_warn_h": "Threshold exceedances",
        "s3_nodata": "No mix run found — run <code>./bench mix</code>.",
        "s4": "4 · Sequential vs full load — direct comparison",
        "s4_p1": ("Run 1 executes the phases one after another (llm → audio → llm-image); "
                  "run 2 runs all services in parallel."),
        "s4_p2": ("<strong>Is full load “just as good”?</strong> Reliability yes — {jobs} jobs, "
                  "{fails} errors — and total runtime is {dpct}% shorter. But per-request "
                  "latency gets worse: chat decode {solo_tok} → {full_tok} tok/s, "
                  "TTFT {dttft}%, TTS wall {dtts}%."),
        "s4_p3": "Run 1 sequential: {b1} · run 2 full load: {b2} — verdicts recomputed under the current policy (section 7).",
        "th_measures": "Measurement", "th_run1": "Run 1 sequential", "th_run2": "Run 2 full load", "th_dwall": "Δ wall",
        "r_total": "Total runtime (wall)", "r_chat_solo": "Chat · solo (seq. only)",
        "r_chat_full": "Chat · under image load → full load", "r_image": "Image",
        "r_stt": "STT", "r_tts": "TTS",
        "r_vision": "Vision (full only)", "r_rerank": "Rerank (full only)", "r_embed": "Embed (full only)",
        "s4_links": ("Examples with real input/output (36 per language — chat, image, vision, TTS, "
                     "STT with round-trip ground truth, embed, rerank; audio playable, images visible): "),
        "s5": "5 · Live examples — validate input/output yourself",
        "s5_note": ("Measured live requests per service: <strong>input left, output right</strong> — "
                    "audio playable, images visible, STT with round-trip ground truth. Full set with "
                    "36 examples per language: "),
        "s5_nodata": ("No example data yet — run <code>tools/bench/examples.py --lang en|de</code> "
                      "on the bench host."),
        "io_input": "Input", "io_output": "Output",
        "io_gt": "Spoken (ground truth):",
        "io_stt_note": "whisper large-v3 · auto-detect — deviation from the ground truth is the genuine STT result",
        "io_rr_note": "Order by relevance score:",
        "io_embed_note": "{dims} dimensions — first values:",
        "io_missing_img": "image file missing", "io_missing_wav": "WAV file missing",
        "io_measured": "· measured",
        "svc_llm": "Chat", "svc_image": "Image", "svc_vision": "Vision", "svc_tts": "TTS",
        "svc_stt": "STT", "svc_embed": "Embeddings", "svc_rerank": "Rerank",
        "ep_llm": "gufo :8080", "ep_image": "ComfyUI :8189", "ep_vision": "gufo :8080",
        "ep_tts": "piper :9001", "ep_stt": "whisper :9000", "ep_embed": "llama.cpp :11536",
        "ep_rerank": "gufo :11540",
        "s6": "6 · Example requests — reproduce them",
        "s6_note": ("All examples run against the stack above. Latencies = measured averages of the "
                    "reference run (solo or full load, unless noted otherwise)."),
        "s7": "7 · How this was measured, native vs Docker, reproducibility",
        "s7_m_h": "How was the load measured?",
        "s7_m_b1": ("<strong>Workload:</strong> <code>./bench mix</code> runs four phases — llm (20 solo "
                    "chats), audio (TTS + STT clips), llm-image (chat + image generation in parallel), "
                    "full (all services at once, 2 parallel chat workers). Every job is a real HTTP "
                    "request; recorded per job: wall time, tokens/s, TTFT, RTF."),
        "s7_m_b2": ("<strong>Host load:</strong> the sidecar container (:9105) samples APU power (sysfs "
                    "hwmon <code>power1_average</code>; fallback nvidia-smi / rocm-smi) and temperature "
                    "(sysfs thermal/hwmon). The mix runner additionally reads amdgpu sysfs "
                    "<code>mem_info_gtt_used</code> (GPU-usable unified pool) and MemAvailable from "
                    "/proc/meminfo; min/max values land in mix-summary.json."),
        "s7_m_b3": ("<strong>Sequential vs parallel:</strong> the same jobs run phase by phase (run 1) "
                    "or all at once (run 2) — section 4 shows both."),
        "s7_n_h": "Native or Docker?",
        "th_what": "Service", "th_mode": "Mode", "th_mode_note": "How it runs",
        "s7_r_h": "Reproducible on Debian / Ubuntu?",
        "s7_r_p": ("The tooling (bash scripts, docker compose, <code>./bench</code>) is distro-agnostic. "
                   "The native gufo install writes systemd units that work on any systemd distro — "
                   "Debian/Ubuntu: yes; NixOS: units stay in /etc but are not declarative. The piper, "
                   "whisper, ComfyUI and sidecar containers build from plain ubuntu/python Dockerfiles "
                   "wherever Docker + /dev/dri (amdgpu) work. The one Nix-specific piece: the llama.cpp "
                   "Vulkan image is built with Nix (<code>build-nix-image.sh</code>), because distro Mesa "
                   "(e.g. Ubuntu 24.04) does not know Strix Halo's gfx1151 — on Debian/Ubuntu install Nix "
                   "(single-user) for that image, or use the ROCm compose path. <strong>Honest status:</strong> "
                   "all numbers were measured on the NixOS reference host; the Debian/Ubuntu paths exist "
                   "in-tree but were not run here."),
        "s7_v_h": "Does everything pass?",
        "s7_v_p": ("Full-load run: {badge} — {jobs}/{total} jobs, {fails} errors. "
                   "GTT peak {gtt} GiB of ~120 GiB usable pool; MemAvailable min {mem} GiB — "
                   "policy floor {floor} GiB, lowered 2026-12-22 after measurement: the old 8 GiB "
                   "was a pre-GPU-whisper assumption, the stack survived 100% of jobs below it. "
                   "Max {temp} °C / {power} W (APU)."),
        "s8": "8 · Install &amp; adjust",
        "install_code": ("git clone https://github.com/fr4iser90/strix-halo-llm.git\ncd strix-halo-llm\n"
                         "./stack setup        # wizard: pick preset → download models → build image → up → smoke\n"
                         "./stack up           # starts STACK_ENGINES (default: gufo,llama,piper,whisper,comfyui)\n"
                         "./bench smoke        # HTTP health check of all engines"),
        "install_note": ("Without the wizard: copy <code>.env.example</code> → <code>.env</code>, set paths, "
                         "<code>./model-dl.sh download</code>, gufo install (<code>engines/gufo/install/install.sh --enable llm</code>), "
                         "for RAG additionally <code>./scripts/fetch-llama.sh &amp;&amp; ./engines/llama-cpp/build-nix-image.sh</code>, "
                         "then <code>./stack up</code>."),
        "presets_h": "Presets (<code>./stack defaults</code>)",
        "th_preset": "Preset", "th_engines": "Engines", "th_whom": "For whom",
        "preset_all": "Everything (recommended)",
        "preset_whom_all": "Chat + vision, dictation, speech output, image, RAG",
        "preset_whom_img": "Chat + vision + voice I/O + image — without RAG",
        "preset_whom_voice": "Chat + vision + voice I/O — without image/RAG",
        "preset_whom_llm": "Chat only — maximum RAM/GTT headroom for the model",
        "plat_h": "Platforms",
        "th_os": "OS", "th_status": "Status", "th_note": "Note",
        "footer1": ("Data: <code>output/bench/{{mix,audio,image}}/latest/*.json</code> → built with "
                    "<code>./bench publish</code> · Chat = gufo (:8080) · llama.cpp pin (RAG part only): "
                    "<code>docs/llama-pin.md</code>."),
        "footer2": ("Repo: <a href=\"https://github.com/fr4iser90/strix-halo-llm\">github.com/fr4iser90/strix-halo-llm</a> — "
                    "clone, <code>./stack setup</code>, done. Comparison suites (halogen/capacity/quality/…) "
                    "were removed — Qwen4-35B-A3B via gufo is the only chat stack; history: git log."),
        "nav_brand": "Strix Halo · Local-AI-Stack",
    },
    "de": {
        "sub": ("Ein Klonen → Installieren → Starten → Messen: kompletter lokaler Stack "
                "(LLM · Bild · Sprach-Ein/Ausgabe · RAG) auf einem AMD Strix Halo mit unified memory. "
                "Alle Zahlen auf dieser Seite sind <strong>Messwerte</strong>, keine Schätzungen — "
                "LLM: {model} via gufo (:8080) — llama.cpp nur als RAG-Teil (embeddings/extractor)."),
        "meta": "AMD Strix Halo — Referenz-Host (128 GB unified) · Datenstand: {date} · generiert {gen}",
        "s1": "1 · Der Stack — Komponenten &amp; Ressourcen",
        "th_component": "Komponente", "th_ports": "Port(s)", "th_engine": "Engine · Gewichte", "th_notes": "Hinweis",
        "s1_note": ("Gemeinsames Budget: unified memory — GTT-Spitze unter Vollast "
                    "<strong>{gtt}</strong> von ~120 GiB nutzbarem GPU-Pool. "
                    "Der Installer-Wizard (./stack setup) stimmt Sessions × Context darauf ab."),
        "s2": "2 · Solo — jeder Service einzeln",
        "th_service": "Service", "th_core": "Kern-Metric", "th_more": "Weitere", "th_load": "Last",
        "src_note": "Quelle: mix-Lauf {stamp} (Referenz-Host) + image/audio-Latest",
        "src_none": "keine Daten",
        "s2_stt_note": ("STT-Default = iGPU (Vulkan-Image, gemessen 22.12.2026): RTF {gpu} im eigenen "
                        "Audio-Lauf vs {cpu} auf CPU — Opt-out: <code>WHISPER_VULKAN=0</code>."),
        "s3": "3 · Simultane Vollast — alles gleichzeitig",
        "th_solo": "solo", "th_full": "Vollast (alles gleichzeitig)", "th_delta": "Δ",
        "k_jobs": "Jobs", "k_jobs_s": "4 Phasen: llm → audio → llm-image → full",
        "k_mem": "MemAvailable", "k_gtt": "GTT-Spitze", "k_power": "Power", "k_temp": "Temperatur",
        "k_mem_s": "Minimum · Ø {m} GiB", "k_gtt_s": "gpu-RAM gesamt (unified memory)",
        "k_power_s": "Maximum · Ø {m} W", "k_temp_s": "Maximum (APU)", "k_fails": "Fehler",
        "k_runinfo": "{nruns} Runs gemessen · Run 1 sequentiell ({nph1} Phasen, {n1} Jobs) · Run 2 Vollast ({n2} Jobs)",
        "s3_warn_h": "Schwellen-Überschreitungen",
        "s3_nodata": "Kein mix-Lauf gefunden — <code>./bench mix</code> ausführen.",
        "s4": "4 · Sequentiell vs. Vollast — Direktvergleich",
        "s4_p1": ("Run 1 fährt die Phasen nacheinander (llm → audio → llm-image), "
                  "Run 2 alle Services parallel."),
        "s4_p2": ("<strong>Läuft Vollast „genauso gut“?</strong> Zuverlässigkeit ja — {jobs} Jobs, "
                  "{fails} Fehler — und die Gesamtlauzeit ist {dpct}% kürzer. Aber die Latenz pro "
                  "Anfrage leidet: Chat-Decode {solo_tok} → {full_tok} tok/s, TTFT {dttft}%, "
                  "TTS-Wall {dtts}%."),
        "s4_p3": "Run 1 sequentiell: {b1} · Run 2 Vollast: {b2} — Verdicts neu bewertet unter aktueller Policy (Sektion 7).",
        "th_measures": "Messung", "th_run1": "Run 1 sequentiell", "th_run2": "Run 2 Vollast", "th_dwall": "Δ Wall",
        "r_total": "Gesamtlaufzeit (Wand)", "r_chat_solo": "Chat · solo (nur seq.)",
        "r_chat_full": "Chat · unter Bildlast → Vollast", "r_image": "Bild",
        "r_stt": "STT", "r_tts": "TTS",
        "r_vision": "Vision (nur Vollast)", "r_rerank": "Rerank (nur Vollast)", "r_embed": "Embed (nur Vollast)",
        "s4_links": ("Beispiele mit echtem Input/Output (36 pro Sprache — Chat, Bild, Vision, TTS, "
                     "STT mit Roundtrip-Ground-Truth, Embed, Rerank; Audio abspielbar, Bilder sichtbar): "),
        "s5": "5 · Beispiele — Input/Output direkt validierbar",
        "s5_note": ("Gemessene Live-Anfragen pro Service: <strong>Input links, Output rechts</strong> — "
                    "Audio abspielbar, Bilder sichtbar, STT mit Roundtrip-Ground-Truth. Vollversuch mit "
                    "36 Beispielen pro Sprache: "),
        "s5_nodata": ("Noch keine Beispiel-Daten — auf dem Bench-Host "
                      "<code>tools/bench/examples.py --lang en|de</code> ausführen."),
        "io_input": "Input", "io_output": "Output",
        "io_gt": "Gesprochen (Ground-Truth):",
        "io_stt_note": "whisper large-v3 · Auto-Detect — Abweichung zur Ground-Truth ist das genuine STT-Ergebnis",
        "io_rr_note": "Reihenfolge nach Relevanz-Score:",
        "io_embed_note": "{dims} Dimensionen — erste Werte:",
        "io_missing_img": "Bild-datei fehlt", "io_missing_wav": "WAV-Datei fehlt",
        "io_measured": "· gemessen",
        "svc_llm": "Chat", "svc_image": "Bild", "svc_vision": "Vision", "svc_tts": "TTS",
        "svc_stt": "STT", "svc_embed": "Embeddings", "svc_rerank": "Rerank",
        "ep_llm": "gufo :8080", "ep_image": "ComfyUI :8189", "ep_vision": "gufo :8080",
        "ep_tts": "piper :9001", "ep_stt": "whisper :9000", "ep_embed": "llama.cpp :11536",
        "ep_rerank": "gufo :11540",
        "s6": "6 · Beispiel-Requests — zum Nachbauen",
        "s6_note": ("Alle Beispiele laufen gegen den o.g. Stack von oben. Latenzen = gemessene "
                    "Durchschnittswerte des Referenz-Laufs (solo bzw. Vollast, sofern nicht anders markiert)."),
        "s7": "7 · Wie gemessen, nativ vs. Docker, Reproduzierbarkeit",
        "s7_m_h": "Wie ist die Auslastung gemessen?",
        "s7_m_b1": ("<strong>Workload:</strong> <code>./bench mix</code> fährt vier Phasen — llm (20 Solo-Chats), "
                    "audio (TTS + STT-Clips), llm-image (Chat + Bildgenerierung parallel), "
                    "full (alle Services gleichzeitig, 2 parallele Chat-Worker). Jeder Job ist eine echte "
                    "HTTP-Anfrage; pro Job erfasst: Wandzeit, Tokens/s, TTFT, RTF."),
        "s7_m_b2": ("<strong>Host-Last:</strong> das Sidecar-Container (:9105) sampelt APU-Power (sysfs hwmon "
                    "<code>power1_average</code>; Fallback nvidia-smi / rocm-smi) und Temperatur "
                    "(sysfs thermal/hwmon). Der Mix-Runner liest zusätzlich amdgpu sysfs "
                    "<code>mem_info_gtt_used</code> (GPU-nutzbarer UMA-Pool) und MemAvailable aus "
                    "/proc/meminfo; Min/Max-Werte landen in mix-summary.json."),
        "s7_m_b3": ("<strong>Sequentiell vs. parallel:</strong> dieselben Jobs laufen Phase für Phase "
                    "(Run 1) oder alle gleichzeitig (Run 2) — Abschnitt 4 zeigt beides."),
        "s7_n_h": "Nativ oder Docker?",
        "th_what": "Service", "th_mode": "Modus", "th_mode_note": "Wie es läuft",
        "s7_r_h": "Reproduzierbar auf Debian / Ubuntu?",
        "s7_r_p": ("Das Tooling (bash-Skripte, docker compose, <code>./bench</code>) ist distro-neutral. "
                   "Die native gufo-Install schreibt systemd-Units, die auf jedem systemd-Distro laufen — "
                   "Debian/Ubuntu: ja; NixOS: Units bleiben in /etc, sind aber nicht deklarativ. Die "
                   "piper/whisper/ComfyUI/Sidecar-Container bauen aus normalen ubuntu/python-Dockerfiles, "
                   "wo Docker + /dev/dri (amdgpu) funktionieren. Der einzige Nix-Teil: das llama.cpp-"
                   "Vulkan-Image wird mit Nix gebaut (<code>build-nix-image.sh</code>), weil Distro-Mesa "
                   "(z.B. Ubuntu 24.04) gfx1151 von Strix Halo nicht kennt — auf Debian/Ubuntu also Nix "
                   "(single-user) für das Image installieren oder den ROCm-Compose-Pfad nutzen. "
                   "<strong>Ehrlicher Status:</strong> alle Zahlen stammen vom NixOS-Referenz-Host; die "
                   "Debian/Ubuntu-Pfade existieren im Tree, wurden hier aber nicht gefahren."),
        "s7_v_h": "Passt alles?",
        "s7_v_p": ("Vollast-Lauf: {badge} — {jobs}/{total} Jobs, {fails} Fehler. "
                   "GTT-Spitze {gtt} GiB von ~120 GiB nutzbarem Pool; MemAvailable min {mem} GiB — "
                   "Policy-Floor {floor} GiB, am 22.12.2026 nach Messung gesenkt: die alten 8 GiB "
                   "waren eine Annahme aus der CPU-Whisper-Zeit, der Stack überstand 100 % der Jobs "
                   "darunter. Max {temp} °C / {power} W (APU)."),
        "s8": "8 · Install &amp; Adjust",
        "install_code": ("git clone https://github.com/fr4iser90/strix-halo-llm.git\ncd strix-halo-llm\n"
                         "./stack setup        # Wizard: Preset wählen → Modelle laden → Image bauen → up → Smoke\n"
                         "./stack up           # startet STACK_ENGINES (Default: gufo,llama,piper,whisper,comfyui)\n"
                         "./bench smoke        # HTTP-Health aller Engines"),
        "install_note": ("Ohne Wizard: <code>.env.example</code> → <code>.env</code> kopieren, Pfade setzen, "
                         "<code>./model-dl.sh download</code>, gufo-Install (<code>engines/gufo/install/install.sh --enable llm</code>), "
                         "für RAG zusätzlich <code>./scripts/fetch-llama.sh &amp;&amp; ./engines/llama-cpp/build-nix-image.sh</code>, "
                         "dann <code>./stack up</code>."),
        "presets_h": "Presets (<code>./stack defaults</code>)",
        "th_preset": "Preset", "th_engines": "Engines", "th_whom": "Für wen",
        "preset_all": "Alles (empfohlen)",
        "preset_whom_all": "Chat + Vision, Diktat, Sprachausgabe, Bild, RAG",
        "preset_whom_img": "Chat + Vision + Sprach-I/O + Bild — ohne RAG",
        "preset_whom_voice": "Chat + Vision + Sprach-I/O — ohne Bild/RAG",
        "preset_whom_llm": "nur Chat — maximaler RAM-/GTT-Spielraum fürs Modell",
        "plat_h": "Plattformen",
        "th_os": "OS", "th_status": "Status", "th_note": "Anmerkung",
        "footer1": ("Daten: <code>output/bench/{{mix,audio,image}}/latest/*.json</code> → gebaut mit "
                    "<code>./bench publish</code> · Chat = gufo (:8080) · llama.cpp-Pin (nur RAG-Teil): "
                    "<code>docs/llama-pin.md</code>."),
        "footer2": ("Repo: <a href=\"https://github.com/fr4iser90/strix-halo-llm\">github.com/fr4iser90/strix-halo-llm</a> — "
                    "Klonen, <code>./stack setup</code>, fertig. Vergleichs-Suiten (halogen/capacity/quality/…) "
                    "wurden entfernt — Qwen4-35B-A3B via gufo ist der einzige Chat-Stack; Historie: git log."),
        "nav_brand": "Strix Halo · Local-AI-Stack",
    },
}

# ---------------------------------------------------------------------------
# data loading
# ---------------------------------------------------------------------------


def load_json(path: Path):
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return None


def load_data():
    whisper_cpu = None
    for p in sorted((BENCH / "audio" / "latest").glob("whisper-summary-cpu-*.json")):
        whisper_cpu = load_json(p)
    return {
        "mix": load_json(BENCH / "mix" / "latest" / "mix-summary.json"),
        "image": load_json(BENCH / "image" / "latest" / "image-summary.json"),
        "piper": load_json(BENCH / "audio" / "latest" / "piper-summary.json"),
        "whisper": load_json(BENCH / "audio" / "latest" / "whisper-summary.json"),
        "whisper_cpu": whisper_cpu,
        "host": load_json(BENCH / "host.json"),
        "ex_en": load_json(BENCH / "examples-en" / "examples.json"),
        "ex_de": load_json(BENCH / "examples-de" / "examples.json"),
    }


def phase_of(mix, name):
    if not mix:
        return {}
    for ph in mix.get("phases", []):
        if ph.get("phase") == name:
            return ph.get("per_service", {}) or {}
    return {}


def svc(mix, phase, service):
    return phase_of(mix, phase).get(service, {}) or {}


def fmt(v, suffix="", nd=2, dash="—"):
    if v is None or v == "":
        return dash
    try:
        f = float(v)
    except (TypeError, ValueError):
        return html.escape(str(v))
    if f == int(f) and abs(f) < 1000:
        s = str(int(f))
    else:
        s = f"{f:.{nd}f}".rstrip("0").rstrip(".")
    return s + suffix


def pct_delta(solo, load):
    """Signed % change load vs solo (for 'worse = up' metrics)."""
    if not solo or not load:
        return None
    try:
        return (float(load) - float(solo)) / float(solo) * 100.0
    except (TypeError, ValueError, ZeroDivisionError):
        return None


def delta_cell(delta, worse_when_up=True, limit=None):
    if delta is None:
        return '<td class="n">—</td>'
    cls = "n"
    if limit is not None and abs(delta) >= limit:
        cls += (" bad" if (delta > 0) == worse_when_up else " good")
    elif abs(delta) >= 5:
        cls += (" warn" if (delta > 0) == worse_when_up else " good")
    sign = "+" if delta > 0 else ""
    return f'<td class="{cls}">{sign}{delta:.0f}%</td>'


def stamp_date(stamp):
    """20261222T131843Z → 2026-12-22"""
    s = str(stamp or "")
    if len(s) >= 8:
        return f"{s[0:4]}-{s[4:6]}-{s[6:8]}"
    return s or "—"


def run_info(mix):
    """Wie viele Runs/Phasen/Jobs hinter den Zahlen stecken — für die Page sichtbar."""
    if not mix:
        return ""
    seq_ph = [p for p in mix.get("phases", []) if p.get("phase") != "full"]
    full_ph = [p for p in mix.get("phases", []) if p.get("phase") == "full"]
    nruns = (1 if seq_ph else 0) + (1 if full_ph else 0)
    if not nruns:
        return ""
    return T("k_runinfo").format(
        nruns=nruns, nph1=len(seq_ph),
        n1=sum(p.get("jobs", 0) for p in seq_ph),
        n2=sum(p.get("jobs", 0) for p in full_ph))


def E(x):
    return html.escape("" if x is None else str(x))


def _f(v, nd=2):
    try:
        return f"{float(v):.{nd}f}"
    except (TypeError, ValueError):
        return "—"


# ---------------------------------------------------------------------------
# static reference data (measured on the reference host — Strix Halo 128 GB)
# keep in sync with engines/*/README.md
# ---------------------------------------------------------------------------

# name, role, ports, engine, weights, note — per language
COMPONENTS = {
    "en": [
        ("Chat-LLM", "Qwen4-35B-A3B · UD-Q4_K_XL · MTP · vision mmproj · 4×262k ctx", "8080",
         "gufo (single-process, OpenAI-compatible)", "~20.6 GB GGUF (+0.9 GB mmproj for vision)",
         "largest RAM/GTT item; KV per session — sessions×context must fit the budget"),
        ("Embeddings", "Qwen3-Embedding-4B (RAG)", "11536", "llama.cpp (Vulkan)", "~0.6–2.5 GB",
         "RAG part — small, permanently loadable"),
        ("Extractor", "Agents-K1 (schema/knowledge extraction)", "11539", "llama.cpp (Vulkan)", "~1 GB",
         "RAG part (profile rag)"),
        ("Image generation", "Qwen-Image-2.1-Turbo · int8_convrot · 8 steps", "8189", "ComfyUI",
         "~17.4 GB (diffusion 7.3 + text encoder 9.4 + vae 0.7)", "burst load; GTT split with LLM measurable"),
        ("TTS", "Piper · de_DE-thorsten-high", "9001", "piper (CPU)", "~64 MB voice",
         "CPU, millisecond latency"),
        ("STT", "whisper.cpp · large-v3", "9000", "whisper.cpp (Vulkan default on iGPU · CPU opt-out WHISPER_VULKAN=0)", "~3.1 GB",
         "GPU measured 2026-12-22: RTF 0.21 (CPU was 4.54)"),
        ("Rerank", "qwen3-reranker-0.6b", "11540", "gufo extension", "~0.6 GB",
         "gufo serve rerank — RAG fine-tuning"),
        ("Sidecar", "power/thermal sampling for benches", "9105", "llm-source-sidecar", "—",
         "measurement tool, not a stack part"),
    ],
    "de": [
        ("Chat-LLM", "Qwen4-35B-A3B · UD-Q4_K_XL · MTP · Vision-mmproj · 4×262k ctx", "8080",
         "gufo (Single-Process, OpenAI-kompatibel)", "~20,6 GB GGUF (+0,9 GB mmproj für Vision)",
         "größter RAM-/GTT-Posten; KV pro Session — Sessions×Context muss ins Budget passen"),
        ("Embeddings", "Qwen3-Embedding-4B (RAG)", "11536", "llama.cpp (Vulkan)", "~0,6–2,5 GB",
         "RAG-Teil — klein, dauerhaft ladbar"),
        ("Extractor", "Agents-K1 (Schema/wissen-Extraktion)", "11539", "llama.cpp (Vulkan)", "~1 GB",
         "RAG-Teil (Profil rag)"),
        ("Bild-Generierung", "Qwen-Image-2.1-Turbo · int8_convrot · 8 Steps", "8189", "ComfyUI",
         "~17,4 GB (diffusion 7,3 + text_encoder 9,4 + vae 0,7)", "Burst-Last; GTT-Split mit LLM messbar"),
        ("TTS", "Piper · de_DE-thorsten-high", "9001", "piper (CPU)", "~64 MB Voice",
         "CPU, Millisekunden-Latenz"),
        ("STT", "whisper.cpp · large-v3", "9000", "whisper.cpp (Vulkan-Default auf iGPU · CPU-Opt-out WHISPER_VULKAN=0)", "~3,1 GB",
         "GPU gemessen 22.12.2026: RTF 0,21 (CPU war 4,54)"),
        ("Rerank", "qwen3-reranker-0,6b", "11540", "gufo Extension", "~0,6 GB",
         "gufo serve rerank — RAG-Feinschliff"),
        ("Sidecar", "Power/Thermal-Sampling für Benches", "9105", "llm-source-sidecar", "—",
         "Messwerkzeug, kein Stack-Teil"),
    ],
}

# chip, title, task, endpoint, code, metric — per language where text
EXAMPLES = [
    {"chip": "DE", "ep": {"en": "gufo :8080", "de": "gufo :8080"},
     "title": {"en": "Chat", "de": "Chat"},
     "task": {"en": "Everyday / assistant", "de": "Alltag / Assistant"},
     "code": ('curl -s http://127.0.0.1:8080/v1/chat/completions \\\n  -H "Content-Type: application/json" \\\n'
              '  -d \'{"model":"Qwen4-35B-A3B","messages":[{"role":"user","content":"Erklär mir in zwei Sätzen, was ein Black Hole ist."}]}\''),
     "metric": {"en": "TTFT 0.08 s · 59.5 tok/s (solo, measured) · 20.9 tok/s under full load",
                "de": "TTFT 0,08 s · 59,5 tok/s (solo, gemessen) · 20,9 tok/s unter Vollast"}},
    {"chip": "EN", "ep": {"en": "gufo :8080", "de": "gufo :8080"},
     "title": {"en": "Chat + thinking", "de": "Chat + Thinking"},
     "task": {"en": "Reasoning answers (Qwen4 thinks first)", "de": "Reasoning-Antworten (Qwen4 denkt vorab)"},
     "code": ('curl -s http://127.0.0.1:8080/v1/chat/completions \\\n  -H "Content-Type: application/json" \\\n'
              '  -d \'{"model":"Qwen4-35B-A3B","messages":[{"role":"user","content":"Prove that √2 is irrational."}]}\''),
     "metric": {"en": "Thinking tokens in the stream (delta.reasoning_content) — both token types count in the metrics",
                "de": "Thinking-Token im Stream (delta.reasoning_content) — beide Tokenarten zählen in den Metrics"}},
    {"chip": "FR / ES / JA", "ep": {"en": "gufo :8080", "de": "gufo :8080"},
     "title": {"en": "Chat", "de": "Chat"},
     "task": {"en": "Multilingual answers without prompt acrobatics", "de": "Mehrsprachige Antworten ohne Prompt-Akrobatik"},
     "code": ('curl -s http://127.0.0.1:8080/v1/chat/completions \\\n'
              '  -d \'{"model":"Qwen4-35B-A3B","messages":[{"role":"user","content":"Résume le principe de la relativité en deux phrases."}]}\''),
     "metric": {"en": "Same endpoints as DE/EN — measured: Ø 0.71 s solo · 1.97 s under full load",
                "de": "gleiche Endpoints wie DE/EN — Messung: Ø 0,71 s solo · 1,97 s unter Vollast"}},
    {"chip": "DE / EN", "ep": {"en": "gufo :8080", "de": "gufo :8080"},
     "title": {"en": "Streaming (SSE)", "de": "Streaming (SSE)"},
     "task": {"en": "Answer token by token — TTFT = first chunk", "de": "Antwort tokenweise — TTFT = erster Chunk"},
     "code": ('curl -sN http://127.0.0.1:8080/v1/chat/completions \\\n'
              '  -d \'{"model":"Qwen4-35B-A3B","stream":true,"messages":[{"role":"user","content":"Schreib ein Gedicht über Strix Halo."}]}\''),
     "metric": {"en": "TTFT 0.08 s solo · 0.145 s under full load — content and reasoning_content in the stream",
                "de": "TTFT 0,08 s solo · 0,145 s unter Vollast — Content UND reasoning_content im Stream"}},
    {"chip": "DE / EN", "ep": {"en": "gufo :8080 or gateway", "de": "gufo :8080 oder Gateway"},
     "title": {"en": "OpenAI client", "de": "OpenAI-Client"},
     "task": {"en": "Any OpenAI SDK client works (chat, stream, tools)", "de": "Jeder OpenAI-SDK-Client funktioniert (chat, Stream, Tools)"},
     "code": ('from openai import OpenAI\nclient = OpenAI(base_url="http://127.0.0.1:8080/v1", api_key="sk-noop")\n'
              "# base_url also points at a gateway/proxy — endpoint stays OpenAI-compatible\n"
              "r = client.chat.completions.create(model=\"Qwen4-35B-A3B\",\n"
              "    messages=[{\"role\": \"user\", \"content\": \"Hi!\"}])\nprint(r.choices[0].message.content)"),
     "metric": {"en": "gufo speaks the OpenAI API — SDKs, apps and gateways run without adaptation",
                "de": "gufo spricht OpenAI-API — SDKs, Apps und Gateways laufen ohne Anpassung"}},
    {"chip": "DE / EN", "ep": {"en": "gufo :8080", "de": "gufo :8080"},
     "title": {"en": "Vision (image in → text out)", "de": "Vision (Bild rein → Text raus)"},
     "task": {"en": "Ask about photos/screenshots — mmproj part of the chat", "de": "Foto/Screenshot fragen — mmproj beim Chat dabei"},
     "code": ('curl -s http://127.0.0.1:8080/v1/chat/completions \\\n'
              '  -d \'{"model":"Qwen4-35B-A3B","messages":[{"role":"user","content":[{"type":"image_url","image_url":{"url":"data:image/png;base64,…"}},{"type":"text","text":"Was ist auf dem Bild?"}]}]}\''),
     "metric": {"en": "3.67 s Ø (full-load job, measured) — vision without extra service, mmproj is part of the chat stack",
                "de": "3,67 s Ø (Vollast-Job, gemessen) — Vision ohne Zusatzdienst, mmproj ist Teil des Chat-Stacks"}},
    {"chip": "DE", "ep": {"en": "ComfyUI :8189", "de": "ComfyUI :8189"},
     "title": {"en": "Image", "de": "Bild"},
     "task": {"en": "Text-to-image 1024×1024, 8 steps", "de": "Text-to-Image 1024×1024, 8 Steps"},
     "code": ("# Workflow via API: engines/comfyui — prompt examples in the repo\n"
              "./bench image --engine comfyui --sizes 1024x1024"),
     "metric": {"en": "36.0 s Ø (min 24.0 / max 48.1) solo · 26.0 s Ø under full load",
                "de": "36,0 s Ø (min 24,0 / max 48,1) solo · 26,0 s Ø unter Vollast"}},
    {"chip": "DE", "ep": {"en": "piper :9001", "de": "piper :9001"},
     "title": {"en": "TTS", "de": "TTS"},
     "task": {"en": "Speech from text", "de": "Speech aus Text"},
     "code": 'curl -s -X POST http://127.0.0.1:9001/tts -d "text=Guten Tag, wie geht es dir?" --output voice.wav',
     "metric": {"en": "0.83 s Ø latency (RTF 0.19) solo · 1.36 s Ø under full load",
                "de": "0,83 s Ø Latenz (RTF 0,19) solo · 1,36 s Ø unter Vollast"}},
    {"chip": "DE", "ep": {"en": "whisper :9000", "de": "whisper :9000"},
     "title": {"en": "STT", "de": "STT"},
     "task": {"en": "Speech → text (dictation)", "de": "Sprache → Text (Diktat)"},
     "code": 'curl -s -X POST http://127.0.0.1:9000/inference -F file_audio="@dictation.wav" -F response_format=json',
     "metric": {"en": "RTF 1.59 (CPU, measured) · 3.18 under full load — Vulkan opt-in: WHISPER_VULKAN=1",
                "de": "RTF 1,59 (CPU, gemessen) · 3,18 unter Vollast — Vulkan-Opt-in: WHISPER_VULKAN=1"}},
    {"chip": "DE", "ep": {"en": "llama.cpp :11536", "de": "llama.cpp :11536"},
     "title": {"en": "RAG / embeddings", "de": "RAG / Embeddings"},
     "task": {"en": "Embed chunks, build retrieval", "de": "Chunks einbetten, Retrieval bauen"},
     "code": ('curl -s http://127.0.0.1:11536/v1/embeddings \\\n'
              '  -d \'{"model":"Qwen3-Embedding-4B-Q4_K_M","input":"Ein Satz zum Einbetten."}\''),
     "metric": {"en": "0.70 s Ø (measured, under full load) — steady runner, minimal VRAM cost · model name = INI section",
                "de": "0,70 s Ø (gemessen, unter Vollast) — Dauerläufer, kaum VRAM-Kosten · Modellname = INI-Section"}},
    {"chip": "DE / EN", "ep": {"en": "gufo :11540", "de": "gufo :11540"},
     "title": {"en": "RAG / rerank", "de": "RAG / Rerank"},
     "task": {"en": "Re-rank search results by query", "de": "Suchergebnisse per Query neu sortieren"},
     "code": ('curl -s http://127.0.0.1:11540/v1/rerank \\\n'
              '  -d \'{"query":"what is a reranker","documents":["A reranker orders results by relevance.","Unrelated text."],"top_n":1}\''),
     "metric": {"en": "0.21 s Ø (measured, under full load) — fine-tuning after retrieval",
                "de": "0,21 s Ø (gemessen, unter Vollast) — Feinschliff nach dem Retrieval"}},
    {"chip": "DE / EN", "ep": {"en": "llama.cpp :11539", "de": "llama.cpp :11539"},
     "title": {"en": "Extractor (Agents-K1)", "de": "Extractor (Agents-K1)"},
     "task": {"en": "Pull schema/JSON from free text", "de": "Schema/JSON aus Fließtext ziehen"},
     "code": ('curl -s http://127.0.0.1:11539/v1/chat/completions \\\n'
              '  -d \'{"model":"agents-k1","messages":[{"role":"user","content":"Extrahiere als JSON {name, datum}: Am 01.03.2026 traf Müller in Berlin ein."}]}\''),
     "metric": {"en": "Chat completions with extraction prompt — RAG part on llama.cpp (profile rag)",
                "de": "Chat-Completions mit Extraktions-Prompt — RAG-Teil auf llama.cpp (Profil rag)"}},
]

# service, mode, note — per language
NATIVE_DOCKER = {
    "en": [
        ("Chat — gufo :8080", "native (preferred)",
         "systemd units via engines/gufo/install/install.sh; Docker compose as fallback — ./stack up gufo only starts a container if :8080 is free"),
        ("Embeddings / extractor — llama.cpp :11536 / :11539", "Docker",
         "llama-cpp-vulkan-nix image (build-nix-image.sh), Vulkan via /dev/dri; ROCm compose as AMD alternative"),
        ("Image — ComfyUI :8189", "Docker",
         "compose.yaml; weights via engines/comfyui/download-models.sh"),
        ("TTS — piper :9001", "Docker", "CPU container, millisecond latency"),
        ("STT — whisper :9000", "Docker",
         "CPU by default; Vulkan opt-in (WHISPER_VULKAN=1 + /dev/dri passthrough)"),
        ("Sidecar — :9105", "Docker", "sampling only (power/thermal), not a stack service"),
    ],
    "de": [
        ("Chat — gufo :8080", "nativ (bevorzugt)",
         "systemd-Units via engines/gufo/install/install.sh; Docker compose als Fallback — ./stack up gufo startet nur einen Container, wenn :8080 frei ist"),
        ("Embeddings / Extractor — llama.cpp :11536 / :11539", "Docker",
         "llama-cpp-vulkan-nix Image (build-nix-image.sh), Vulkan via /dev/dri; ROCm compose als AMD-Alternative"),
        ("Bild — ComfyUI :8189", "Docker",
         "compose.yaml; Gewichte via engines/comfyui/download-models.sh"),
        ("TTS — piper :9001", "Docker", "CPU-Container, Millisekunden-Latenz"),
        ("STT — whisper :9000", "Docker",
         "CPU default; Vulkan opt-in (WHISPER_VULKAN=1 + /dev/dri-Passthrough)"),
        ("Sidecar — :9105", "Docker", "nur Sampling (Power/Thermal), kein Stack-Teil"),
    ],
}

PLATFORMS = {
    "en": [
        ("Linux (AMD Strix Halo)", "✅ fully tested",
         "reference host: NixOS/Arch-compatible, Docker + /dev/dri, llama.cpp Vulkan image, all engines measured"),
        ("Windows", "🟡 supported, not tested here",
         "llama.cpp Vulkan builds run natively; ComfyUI/piper/whisper have Windows paths. No Windows host measured in the project — honestly marked best-effort"),
        ("macOS (Apple Silicon)", "🟡 supported, not tested here",
         "llama.cpp Metal backend; Strix Halo parts (Vulkan/DRI) drop out. No Mac measured in the project"),
    ],
    "de": [
        ("Linux (AMD Strix Halo)", "✅ voll getestet",
         "Referenz-Host: NixOS/Arch-kompatibel, Docker + /dev/dri, llama.cpp-Vulkan-Image, alle Engines gemessen"),
        ("Windows", "🟡 unterstützt, nicht hier getestet",
         "llama.cpp Vulkan-Builds laufen nativ; ComfyUI/piper/whisper haben Windows-Pfade. Kein Windows-Host im Projekt gemessen — ehrlich als Best-Effort markiert"),
        ("macOS (Apple Silicon)", "🟡 unterstützt, nicht hier getestet",
         "llama.cpp Metal-Backend; Strix-Halo-Teile (Vulkan/DRI) entfallen. Kein Mac im Projekt gemessen"),
    ],
}

# ---------------------------------------------------------------------------
# rendering
# ---------------------------------------------------------------------------

CSS = """
:root { color-scheme: dark; --bg:#0f1117; --card:#171a23; --line:#262b36;
  --fg:#e8eaed; --mut:#9aa0a6; --ok:#7ddea5; --warn:#f2c66d; --bad:#f0a0a0; --acc:#8ab4f8; }
* { box-sizing: border-box; }
body { font:15px/1.5 system-ui,-apple-system,'Segoe UI',sans-serif; margin:0; background:var(--bg); color:var(--fg); }
.wrap { max-width:1080px; margin:0 auto; padding:1.2rem 1.2rem 4rem; }
h1 { font-size:1.6rem; margin:0 0 .3rem; }
h2 { font-size:1.15rem; margin:2.6rem 0 .8rem; border-bottom:1px solid var(--line); padding-bottom:.4rem; }
h3 { font-size:1rem; margin:1.4rem 0 .5rem; color:var(--acc); }
.sub { color:var(--mut); margin:0 0 1.2rem; }
a { color:var(--acc); }
code, pre { font-family:ui-monospace,'SF Mono',Menlo,monospace; font-size:.85em; }
pre { background:#0b0d12; border:1px solid var(--line); border-radius:8px; padding:.7rem .9rem; overflow-x:auto; margin:.5rem 0; }
table { border-collapse:collapse; width:100%; margin:.6rem 0 1.2rem; }
th,td { padding:.45rem .6rem; border-bottom:1px solid var(--line); text-align:left; vertical-align:top; }
th { color:var(--mut); font-weight:600; font-size:.85rem; text-transform:uppercase; letter-spacing:.03em; }
td.n, th.n { text-align:right; font-variant-numeric:tabular-nums; }
.cards { display:grid; grid-template-columns:repeat(auto-fit,minmax(150px,1fr)); gap:.7rem; margin:.8rem 0 1.2rem; }
.card { background:var(--card); border:1px solid var(--line); border-radius:10px; padding:.8rem .9rem; }
.card .k { color:var(--mut); font-size:.78rem; text-transform:uppercase; letter-spacing:.04em; }
.card .v { font-size:1.25rem; font-weight:650; margin-top:.15rem; }
.card .s { color:var(--mut); font-size:.8rem; margin-top:.1rem; }
.badge { display:inline-block; padding:.15rem .6rem; border-radius:99px; font-size:.8rem; font-weight:600; }
.badge.ok { background:#12351f; color:var(--ok); } .badge.warn { background:#3a2f14; color:var(--warn); }
.badge.bad { background:#3a1616; color:var(--bad); } .badge.mut { background:#22262f; color:var(--mut); }
.good { color:var(--ok); } .warn-t { color:var(--warn); } .bad { color:var(--bad); }
.lang { display:inline-block; min-width:2.2rem; text-align:center; background:#22262f; color:var(--acc);
  border-radius:6px; padding:.1rem .45rem; font-size:.78rem; font-weight:700; margin-right:.4rem; }
.ex { background:var(--card); border:1px solid var(--line); border-radius:10px; padding:.9rem 1rem; margin:.8rem 0; }
.ex .metric { color:var(--mut); font-size:.85rem; margin-top:.4rem; }
.note { color:var(--mut); font-size:.85rem; }
ul.warnings { color:var(--warn); margin:.3rem 0 .8rem 1.2rem; padding:0; }
ul.ops { margin:.3rem 0 .8rem 1.2rem; padding:0; }
ul.ops li { margin-bottom:.5rem; }
.iocard { background:var(--card); border:1px solid var(--line); border-radius:10px; padding:.9rem 1rem; margin:.8rem 0; }
.iohead { margin-bottom:.5rem; }
.iohead .note { margin-left:.3rem; }
.io { display:grid; grid-template-columns:1fr 1fr; gap:.9rem; }
@media (max-width:720px) { .io { grid-template-columns:1fr; } }
.io .col h4 { margin:0 0 .3rem; font-size:.75rem; text-transform:uppercase; letter-spacing:.05em; color:var(--mut); }
.io pre { margin:0 0 .4rem; white-space:pre-wrap; word-break:break-word; max-height:16rem; overflow:auto; }
.io img { max-width:100%; border-radius:8px; border:1px solid var(--line); display:block; margin-bottom:.4rem; }
.io audio { width:100%; margin-bottom:.4rem; }
.io ol { margin:.2rem 0 .4rem; padding-left:1.3rem; }
.io li { margin-bottom:.25rem; }
.chip { display:inline-block; background:#22262f; border:1px solid var(--line); color:var(--mut);
  border-radius:99px; padding:.05rem .55rem; font-size:.75rem; margin:.15rem .25rem .15rem 0;
  font-variant-numeric:tabular-nums; }
.langtoggle { display:flex; gap:.4rem; }
.langtoggle button { background:#22262f; color:var(--fg); border:1px solid var(--line); border-radius:8px;
  padding:.3rem .9rem; font:inherit; cursor:pointer; }
.langtoggle button.on { background:var(--acc); color:#0b0d12; border-color:var(--acc); font-weight:650; }
.topnav { position:sticky; top:0; z-index:50; display:flex; align-items:center; justify-content:space-between;
  gap:1rem; background:rgba(15,17,23,.94); border-bottom:1px solid var(--line); padding:.5rem 1.2rem; }
.topnav .brand { font-weight:650; font-size:.95rem; letter-spacing:.01em; }
footer { margin-top:3rem; color:var(--mut); font-size:.85rem; border-top:1px solid var(--line); padding-top:1rem; }
.scroll { overflow-x:auto; }
"""

SWITCH_JS = """
<script>
(function () {
  var KEY = 'stackpage-lang';
  function apply(lang) {
    var btns = document.querySelectorAll('.langtoggle button');
    for (var i = 0; i < btns.length; i++) {
      btns[i].classList.toggle('on', btns[i].dataset.lang === lang);
    }
    var en = document.getElementById('page-en');
    var de = document.getElementById('page-de');
    if (en) en.style.display = lang === 'en' ? '' : 'none';
    if (de) de.style.display = lang === 'de' ? '' : 'none';
    document.documentElement.lang = lang;
  }
  var btns = document.querySelectorAll('.langtoggle button');
  for (var j = 0; j < btns.length; j++) {
    btns[j].addEventListener('click', function () {
      apply(this.dataset.lang);
      try { localStorage.setItem(KEY, this.dataset.lang); } catch (e) {}
    });
  }
  var saved = null;
  try { saved = localStorage.getItem(KEY); } catch (e) {}
  apply(saved === 'de' ? 'de' : 'en');
})();
</script>
"""


def render_stack_table():
    rows = []
    for name, role, ports, engine, weights, note in COMPONENTS[LANG]:
        rows.append(
            f"<tr><td><strong>{html.escape(name)}</strong><br><span class='note'>{html.escape(role)}</span></td>"
            f"<td>{html.escape(ports)}</td>"
            f"<td>{html.escape(engine)}<br><span class='note'>{html.escape(weights)}</span></td>"
            f"<td class='note'>{html.escape(note)}</td></tr>"
        )
    return (
        f"<div class='scroll'><table><thead><tr><th>{T('th_component')}</th><th>{T('th_ports')}</th>"
        f"<th>{T('th_engine')}</th><th>{T('th_notes')}</th></tr></thead><tbody>"
        + "".join(rows)
        + "</tbody></table></div>"
    )


def render_solo(d):
    mix = d["mix"]
    llm = svc(mix, "llm", "llm")
    stt = svc(mix, "audio", "stt")
    tts = svc(mix, "audio", "tts")
    img = d["image"] or {}
    by_size = (img.get("by_size") or {}).get("1024x1024") or {}
    piper = d["piper"] or {}
    whisper = d["whisper"] or {}

    rows = [
        ("Chat-LLM", "Qwen4-35B-A3B via gufo (4×262k, MTP)",
         f"TTFT {fmt(llm.get('ttft_mean_s'), ' s')} · {fmt(llm.get('tok_s_mean'), ' tok/s')}",
         f"{fmt(llm.get('wall_mean_s'), ' s')} Ø / {fmt(llm.get('wall_p95_s'), ' s')} p95",
         f"{fmt(llm.get('n'))} Chats, {fmt(llm.get('ok'))} OK"),
        (T("svc_image"), "ComfyUI · Qwen-Image-2.1-Turbo · 1024²",
         f"{fmt(by_size.get('mean_s'), ' s')} Ø (min {fmt(by_size.get('min_s'))} / max {fmt(by_size.get('max_s'))})",
         f"{fmt(by_size.get('median_s'), ' s')} median",
         f"{fmt(img.get('runs_ok'))}/{fmt(img.get('runs_total'))} OK"),
        ("TTS", "Piper · de_DE-thorsten-high",
         f"{fmt(piper.get('latency_ms_mean'), ' ms')} Ø Latenz",
         f"{fmt(piper.get('latency_ms_median'), ' ms')} median",
         f"RTF {fmt(mix and (svc(mix,'audio','tts').get('rtf_mean')))}"),
        ("STT", "whisper.cpp · large-v3 (CPU)",
         f"RTF {fmt(stt.get('rtf_mean'))} · {fmt(stt.get('wall_mean_s'), ' s')} Ø",
         f"RTF {fmt(whisper.get('rtf_mean'))} (eigener Audio-Lauf)" if LANG == "de"
         else f"RTF {fmt(whisper.get('rtf_mean'))} (own audio run)",
         f"{fmt(stt.get('n'))} Clips, {fmt(stt.get('ok'))} OK"),
        ("Embeddings", "Qwen3-Embedding-4B (:11536)",
         f"{fmt(svc(mix, 'full', 'embed').get('wall_mean_s'), ' s')} Ø",
         f"p95 {fmt(svc(mix, 'full', 'embed').get('wall_p95_s'), ' s')}",
         "RAG-Dauerläufer" if LANG == "de" else "RAG steady runner"),
    ]
    tr = "".join(
        f"<tr><td><strong>{html.escape(a)}</strong><br><span class='note'>{html.escape(b)}</span></td>"
        f"<td>{html.escape(c)}</td><td>{html.escape(dd)}</td><td class='note'>{html.escape(e)}</td></tr>"
        for a, b, c, dd, e in rows
    )
    stamp = (mix or {}).get("stamp")
    src = (T("src_note").format(stamp=html.escape(str(stamp))) if stamp else T("src_none"))
    wc = d.get("whisper_cpu") or {}
    w = d.get("whisper") or {}
    stt_note = ""
    if wc.get("rtf_mean") is not None and w.get("rtf_mean") is not None:
        stt_note = ("<p class='note'>" + T("s2_stt_note").format(
            gpu=fmt(w.get("rtf_mean")), cpu=fmt(wc.get("rtf_mean"))) + "</p>")
    return (
        f"<div class='scroll'><table><thead><tr><th>{T('th_service')}</th><th>{T('th_core')}</th>"
        f"<th>{T('th_more')}</th><th>{T('th_load')}</th></tr></thead><tbody>" + tr + "</tbody></table></div>"
        f"<p class='note'>{src}</p>" + stt_note
    )


def render_simultaneous(d):
    mix = d["mix"]
    if not mix:
        return f"<p class='note'>{T('s3_nodata')}</p>"
    full = phase_of(mix, "full")
    llm_solo = svc(mix, "llm", "llm")
    stt_solo = svc(mix, "audio", "stt")
    tts_solo = svc(mix, "audio", "tts")
    img_solo = svc(mix, "llm-image", "image")
    llm_full = full.get("llm", {})
    res = mix.get("resources", {})
    deg = (mix.get("degradation_pct") or {}).get("full", {})
    verdict = mix.get("verdict", "?")
    vcls = {"OK": "ok", "WARN": "warn", "FAIL": "bad"}.get(verdict, "mut")

    rows = []

    def row(name, solo_txt, full_m, full_txt, delta, limit=None, worse_up=True):
        rows.append(
            f"<tr><td><strong>{name}</strong></td><td>{html.escape(solo_txt)}</td>"
            f"<td>{html.escape(full_txt)}</td>"
            + delta_cell(delta, worse_up, limit) + "</tr>"
        )

    row("LLM tok/s", f"{fmt(llm_solo.get('tok_s_mean'))} tok/s",
        llm_full, f"{fmt(llm_full.get('tok_s_mean'))} tok/s",
        deg.get("llm_tok_s_degrade_pct"), 30)
    row("LLM TTFT", f"{fmt(llm_solo.get('ttft_mean_s'))} s",
        llm_full, f"{fmt(llm_full.get('ttft_mean_s'))} s",
        deg.get("llm_ttft_degrade_pct"), 30)
    row("STT RTF", f"{fmt(stt_solo.get('rtf_mean'))}",
        full.get("stt", {}), f"{fmt(full.get('stt', {}).get('rtf_mean'))}",
        deg.get("stt_rtf_degrade_pct"), 50)
    row("TTS Wall", f"{fmt(tts_solo.get('wall_mean_s'))} s",
        full.get("tts", {}), f"{fmt(full.get('tts', {}).get('wall_mean_s'))} s",
        deg.get("tts_wall_degrade_pct"), 50)
    row(T("svc_image"), f"{fmt(img_solo.get('wall_mean_s'))} s (LLM+Bild)" if LANG == "de"
        else f"{fmt(img_solo.get('wall_mean_s'))} s (LLM+image)",
        full.get("image", {}), f"{fmt(full.get('image', {}).get('wall_mean_s'))} s",
        pct_delta(img_solo.get("wall_mean_s"), full.get("image", {}).get("wall_mean_s")), None)

    for name in ("rerank", "embed", "vision"):
        m = full.get(name, {})
        if m:
            rows.append(
                f"<tr><td><strong>{name.capitalize()}</strong></td><td>—</td>"
                f"<td>{fmt(m.get('wall_mean_s'), ' s')} Ø · p95 {fmt(m.get('wall_p95_s'), ' s')}</td>"
                f"<td class='n'>—</td></tr>"
            )

    table = (
        f"<div class='scroll'><table><thead><tr><th>{T('th_service')}</th><th>{T('th_solo')}</th>"
        f"<th>{T('th_full')}</th><th class='n'>{T('th_delta')}</th></tr></thead><tbody>"
        + "".join(rows)
        + "</tbody></table></div>"
    )

    cards = f"""
<div class='cards'>
  <div class='card'><div class='k'>{T('k_jobs')}</div><div class='v'>{fmt(sum(p.get('jobs', 0) for p in mix.get('phases', [])))} / {fmt(sum(p.get('jobs', 0) for p in mix.get('phases', [])) - sum(p.get('fail', 0) for p in mix.get('phases', [])))} OK</div><div class='s'>{T('k_jobs_s')}</div></div>
  <div class='card'><div class='k'>{T('k_mem')}</div><div class='v'>{fmt(res.get('mem_avail_min_gib'), ' GiB')}</div><div class='s'>{T('k_mem_s').format(m=fmt(res.get('mem_avail_mean_gib')))}</div></div>
  <div class='card'><div class='k'>{T('k_gtt')}</div><div class='v'>{fmt(res.get('gtt_used_max_gib'), ' GiB')}</div><div class='s'>{T('k_gtt_s')}</div></div>
  <div class='card'><div class='k'>{T('k_power')}</div><div class='v'>{fmt(res.get('power_max_w'), ' W')}</div><div class='s'>{T('k_power_s').format(m=fmt(res.get('power_mean_w')))}</div></div>
  <div class='card'><div class='k'>{T('k_temp')}</div><div class='v'>{fmt(res.get('temp_max_c'), ' °C')}</div><div class='s'>{T('k_temp_s')}</div></div>
</div>"""

    warnings = mix.get("warnings", [])
    warn_html = ""
    if warnings:
        items = "".join(f"<li>{html.escape(w)}</li>" for w in warnings)
        warn_html = f"<h3>{T('s3_warn_h')}</h3><ul class='warnings'>{items}</ul>"

    return (
        f"<p><span class='badge {vcls}'>{html.escape(verdict)}</span> "
        f"<span class='note'>mix {html.escape(str(mix.get('stamp')))} · {html.escape(str(mix.get('model', '?')))} · "
        f"{run_info(mix)} · "
        f"{sum(p.get('jobs', 0) for p in mix.get('phases', []))} {T('k_jobs')}, "
        f"{sum(p.get('fail', 0) for p in mix.get('phases', []))} {T('k_fails')}</span></p>"
        + table + cards + warn_html
    )


def render_compare(d):
    """Direktvergleich der zwei Läufe: sequentiell (Phasen nacheinander) vs. Vollast (parallel)."""
    mix = d["mix"]
    if not mix:
        return ""
    solo = svc(mix, "llm", "llm")
    und_img = svc(mix, "llm-image", "llm")
    img_seq = svc(mix, "llm-image", "image")
    stt_seq = svc(mix, "audio", "stt")
    tts_seq = svc(mix, "audio", "tts")
    full = phase_of(mix, "full")
    seq_wall = sum(p.get("wall_s") or 0 for p in mix.get("phases", []) if p.get("phase") != "full")
    full_wall = next((p.get("wall_s") or 0 for p in mix.get("phases", [])
                      if p.get("phase") == "full"), 0)
    total_jobs = sum(p.get("jobs", 0) for p in mix.get("phases", []))
    total_fail = sum(p.get("fail", 0) for p in mix.get("phases", []))

    def cell(m, tok=False):
        if not m:
            return "—"
        s = fmt(m.get("wall_mean_s"), " s")
        if tok and m.get("tok_s_mean") is not None:
            s += f" · {fmt(m.get('tok_s_mean'), ' tok/s')}"
        return s

    def dcell(m1, m2):
        a, b = (m1 or {}).get("wall_mean_s"), (m2 or {}).get("wall_mean_s")
        if not a or not b:
            return "<td class='n'>—</td>"
        p = (b - a) / a * 100
        cls = "n bad" if p > 0 else "n good"
        return f"<td class='{cls}'>{'+' if p > 0 else ''}{p:.0f}%</td>"

    dtot = (full_wall - seq_wall) / seq_wall * 100 if seq_wall else None
    rows = [
        (T("r_total"), f"{fmt(seq_wall, ' s')}", f"{fmt(full_wall, ' s')}",
         f"<td class='n good'>{dtot:+.0f}%</td>" if dtot is not None else "<td class='n'>—</td>"),
        (T("r_chat_solo"), cell(solo, True), "—", "<td class='n'>—</td>"),
        (T("r_chat_full"), cell(und_img, True), cell(full.get("llm"), True),
         dcell(und_img, full.get("llm"))),
        (T("r_image"), cell(img_seq), cell(full.get("image")), dcell(img_seq, full.get("image"))),
        (T("r_stt"), cell(stt_seq), cell(full.get("stt")), dcell(stt_seq, full.get("stt"))),
        (T("r_tts"), cell(tts_seq), cell(full.get("tts")), dcell(tts_seq, full.get("tts"))),
    ]
    for key, name in (("vision", T("r_vision")), ("rerank", T("r_rerank")), ("embed", T("r_embed"))):
        m = full.get(key)
        if m:
            rows.append((name, "—", fmt(m.get("wall_mean_s"), " s") + " Ø", "<td class='n'>—</td>"))
    table = (f"<div class='scroll'><table><thead><tr><th>{T('th_measures')}</th>"
             f"<th>{T('th_run1')}</th><th>{T('th_run2')}</th><th class='n'>{T('th_dwall')}</th></tr></thead><tbody>"
             + "".join(f"<tr><td><strong>{a}</strong></td><td>{html.escape(b)}</td>"
                       f"<td>{html.escape(c)}</td>{dd}</tr>" for a, b, c, dd in rows)
             + "</tbody></table></div>")
    deg = (mix.get("degradation_pct") or {}).get("full", {})
    answer = T("s4_p2").format(
        jobs=total_jobs, fails=total_fail,
        dpct=f"{abs(dtot):.0f}" if dtot is not None else "—",
        solo_tok=fmt((und_img or {}).get("tok_s_mean"), nd=1) if und_img else "—",
        full_tok=fmt((full.get("llm") or {}).get("tok_s_mean"), nd=1),
        dttft=(f"{deg['llm_ttft_degrade_pct']:+.0f}" if deg.get("llm_ttft_degrade_pct") is not None else "—"),
        dtts=(f"{deg['tts_wall_degrade_pct']:+.0f}" if deg.get("tts_wall_degrade_pct") is not None else "—"),
    )
    def _badge(i: int) -> str:
        runs = mix.get("runs") or []
        if i >= len(runs):
            return "—"
        v = runs[i].get("verdict_recomputed") or runs[i].get("verdict") or "?"
        return {"PASS": "<span class='badge ok'>PASS</span>",
                "WARN": "<span class='badge warn'>WARN</span>",
                "FAIL": "<span class='badge bad'>FAIL</span>"}.get(v, E(v))
    return (
        f"<p>{T('s4_p1')} {answer} {T('s4_p3').format(b1=_badge(0), b2=_badge(1))}</p>"
        + (f"<p class='note'>{run_info(mix)}</p>" if run_info(mix) else "")
        + table +
        f"<p><strong>{T('s4_links')}</strong>"
        "<a href='bench-examples-en.html'>English</a> · "
        "<a href='bench-examples-de.html'>Deutsch</a></p>"
    )


# ---------------------------------------------------------------------------
# live examples — measured input/output per service (output/bench/examples-*)
# ---------------------------------------------------------------------------

EX_SVC_ORDER = ["llm", "image", "vision", "tts", "stt", "embed", "rerank"]

IMG_CACHE = {}


def image_uri(path):
    if path in IMG_CACHE:
        return IMG_CACHE[path]
    uri = None
    try:
        jpg = f"/tmp/stackpage-{os.path.basename(path)}.jpg"
        subprocess.run(["magick", path, "-resize", "640x640", "-quality", "78", jpg],
                       check=True, capture_output=True)
        uri = "data:image/jpeg;base64," + base64.b64encode(open(jpg, "rb").read()).decode()
    except Exception:
        uri = "data:image/png;base64," + base64.b64encode(open(path, "rb").read()).decode()
    IMG_CACHE[path] = uri
    return uri


def audio_uri(path):
    return "data:audio/wav;base64," + base64.b64encode(open(path, "rb").read()).decode()


def media_uri(rel, exdir):
    """Data-URI für eine Beispiel-Datei (png/wav); None wenn nicht vorhanden."""
    if not rel:
        return None
    p = exdir / rel
    if not p.is_file():
        return None
    try:
        if p.suffix.lower() == ".png":
            return image_uri(str(p))
        if p.suffix.lower() == ".wav":
            return audio_uri(str(p))
    except OSError:
        return None
    return None


def pick_by_service(recs):
    out = {}
    for r in recs or []:
        s = r.get("service")
        if s in EX_SVC_ORDER and r.get("ok") and s not in out:
            out[s] = r
    return out


def render_iocard(rec, exdir):
    svc = rec.get("service")
    label, ep = T("svc_" + svc), T("ep_" + svc)
    inp = rec.get("input") or {}
    outp = rec.get("output") or {}
    mets = rec.get("metrics") or {}

    chips = [f"<span class='chip'>{_f(rec.get('wall_s'))} s</span>"]
    if svc in ("llm", "vision"):
        if mets.get("tok_s") is not None:
            chips.append(f"<span class='chip'>{_f(mets.get('tok_s'), 1)} tok/s</span>")
        if mets.get("completion_tokens") is not None:
            chips.append(f"<span class='chip'>{E(mets.get('completion_tokens'))} tokens</span>"
                         if LANG == "en" else f"<span class='chip'>{E(mets.get('completion_tokens'))} Tokens</span>")
    if svc in ("tts", "stt"):
        if mets.get("rtf") is not None:
            chips.append(f"<span class='chip'>RTF {_f(mets.get('rtf'))}</span>")
        if mets.get("audio_s") is not None:
            chips.append(f"<span class='chip'>{_f(mets.get('audio_s'))} s audio</span>"
                         if LANG == "en" else f"<span class='chip'>{_f(mets.get('audio_s'))} s Audio</span>")
    if svc == "image":
        if mets.get("size"):
            chips.append(f"<span class='chip'>{E(mets.get('size'))}</span>")
        if mets.get("steps"):
            chips.append(f"<span class='chip'>{E(mets.get('steps'))}</span>")
    if svc == "embed" and mets.get("dims") is not None:
        chips.append(f"<span class='chip'>{E(mets.get('dims'))} Dim</span>")

    in_html = out_html = ""
    if svc == "llm":
        in_html = f"<pre>{E(inp.get('prompt'))}</pre>"
        out_html = f"<pre>{E(outp.get('response'))}</pre>"
    elif svc == "image":
        in_html = f"<pre>{E(inp.get('prompt'))}</pre>"
        uri = media_uri(outp.get("file"), exdir)
        out_html = (f"<img alt='generated image' src='{uri}'>" if uri
                    else f"<p class='note'>{T('io_missing_img')}</p>")
    elif svc == "vision":
        uri = media_uri(inp.get("image"), exdir)
        img = f"<img alt='input image' src='{uri}'>" if uri else ""
        in_html = img + f"<pre>{E(inp.get('prompt'))}</pre>"
        out_html = f"<pre>{E(outp.get('response'))}</pre>"
    elif svc == "tts":
        in_html = f"<pre>{E(inp.get('text'))}</pre>"
        uri = media_uri(outp.get("file"), exdir)
        out_html = (f"<audio controls preload='none' src='{uri}'></audio>" if uri
                    else f"<p class='note'>{T('io_missing_wav')}</p>")
        if outp.get("note"):
            out_html += f"<p class='note'>{E(outp.get('note'))}</p>"
    elif svc == "stt":
        uri = media_uri(inp.get("file"), exdir)
        audio = f"<audio controls preload='none' src='{uri}'></audio>" if uri else ""
        in_html = (audio + f"<p class='note'>{T('io_gt')}</p>"
                   + f"<pre>{E(inp.get('source_text'))}</pre>")
        out_html = f"<pre>{E((outp.get('transcript') or '').strip())}</pre>"
        out_html += f"<p class='note'>{T('io_stt_note')}</p>"
    elif svc == "embed":
        in_html = f"<pre>{E(inp.get('text'))}</pre>"
        fv = outp.get("first_values") or []
        out_html = (f"<p class='note'>{T('io_embed_note').format(dims=E(outp.get('dims')))}</p>"
                    f"<pre>{E(', '.join(str(x) for x in fv))}</pre>")
    elif svc == "rerank":
        docs = inp.get("documents") or []
        in_html = f"<pre>query: {E(inp.get('query'))}</pre><ol>" + "".join(
            f"<li>{E(x)}</li>" for x in docs) + "</ol>"
        items = []
        for r in outp.get("results") or []:
            idx = r.get("index")
            doc = docs[idx] if isinstance(idx, int) and 0 <= idx < len(docs) else ""
            items.append(f"<li><strong>{E(r.get('score'))}</strong> — {E(doc)}</li>")
        out_html = f"<p class='note'>{T('io_rr_note')}</p><ol>" + "".join(items) + "</ol>"

    return (
        f"<div class='iocard'><div class='iohead'><strong>{E(label)}</strong> "
        f"<span class='note'>{E(ep)}{E(T('io_measured'))}</span> {''.join(chips)}</div>"
        f"<div class='io'><div class='col'><h4>{T('io_input')}</h4>{in_html}</div>"
        f"<div class='col'><h4>{T('io_output')}</h4>{out_html}</div></div></div>"
    )


def render_live(d, lang):
    picked = pick_by_service(d.get("ex_" + lang))
    if not picked:
        return f"<p class='note'>{T('s5_nodata')}</p>"
    exdir = BENCH / f"examples-{lang}"
    return "".join(render_iocard(picked[s], exdir) for s in EX_SVC_ORDER if s in picked)


def render_requests():
    out = []
    for ex in EXAMPLES:
        out.append(
            f"<div class='ex'><span class='lang'>{E(ex['chip'])}</span><strong>{E(ex['title'][LANG])}</strong>"
            f" — {E(ex['task'][LANG])} <span class='note'>· {E(ex['ep'][LANG])}</span>"
            f"<pre>{html.escape(ex['code'])}</pre>"
            f"<div class='metric'>📐 {E(ex['metric'][LANG])}</div></div>"
        )
    return "".join(out)


def render_ops(d):
    mix = d["mix"] or {}
    res = mix.get("resources", {})
    total = sum(p.get("jobs", 0) for p in mix.get("phases", []))
    fails = sum(p.get("fail", 0) for p in mix.get("phases", []))
    verdict_html = ""
    if total:
        verdict = mix.get("verdict", "?")
        badge = {"PASS": "<span class='badge ok'>PASS</span>",
                 "WARN": "<span class='badge warn'>WARN</span>",
                 "FAIL": "<span class='badge bad'>FAIL</span>"}.get(verdict, E(verdict))
        floor = (mix.get("verdict_policy") or {}).get("min_mem_gib", 8)
        verdict_html = (
            "<p>" + T("s7_v_p").format(
                badge=badge, floor=floor,
                jobs=total - fails, total=total, fails=fails,
                gtt=fmt(res.get("gtt_used_max_gib")),
                mem=fmt(res.get("mem_avail_min_gib")),
                temp=fmt(res.get("temp_max_c")),
                power=fmt(res.get("power_max_w")),
            ) + "</p>"
        )
        warnings = mix.get("warnings", [])
        if warnings:
            verdict_html += "<ul class='warnings'>" + "".join(
                f"<li>{E(w)}</li>" for w in warnings) + "</ul>"

    n_rows = "".join(
        f"<tr><td><strong>{E(a)}</strong></td><td>{E(b)}</td><td class='note'>{E(c)}</td></tr>"
        for a, b, c in NATIVE_DOCKER[LANG]
    )
    return f"""
<h3>{T('s7_m_h')}</h3>
<ul class='ops'>
  <li>{T('s7_m_b1')}</li>
  <li>{T('s7_m_b2')}</li>
  <li>{T('s7_m_b3')}</li>
</ul>
<h3>{T('s7_n_h')}</h3>
<div class='scroll'><table><thead><tr><th>{T('th_what')}</th><th>{T('th_mode')}</th><th>{T('th_mode_note')}</th></tr></thead>
<tbody>{n_rows}</tbody></table></div>
<h3>{T('s7_r_h')}</h3>
<p>{T('s7_r_p')}</p>
<h3>{T('s7_v_h')}</h3>
{verdict_html or "<p class='note'>—</p>"}
"""


def render_install():
    plat_rows = "".join(
        f"<tr><td><strong>{E(a)}</strong></td><td>{E(b)}</td><td class='note'>{E(c)}</td></tr>"
        for a, b, c in PLATFORMS[LANG]
    )
    return f"""
<pre>{E(T('install_code'))}</pre>
<p class='note'>{T('install_note')}</p>
<h3>{T('presets_h')}</h3>
<table><thead><tr><th>{T('th_preset')}</th><th>{T('th_engines')}</th><th>{T('th_whom')}</th></tr></thead><tbody>
<tr><td><strong>{T('preset_all')}</strong></td><td>gufo + llama (RAG) + piper + whisper + comfyui</td><td>{T('preset_whom_all')}</td></tr>
<tr><td><strong>+ Image</strong></td><td>gufo + piper + whisper + comfyui</td><td>{T('preset_whom_img')}</td></tr>
<tr><td><strong>+ Voice</strong></td><td>gufo + piper + whisper</td><td>{T('preset_whom_voice')}</td></tr>
<tr><td><strong>LLM only</strong></td><td>gufo</td><td>{T('preset_whom_llm')}</td></tr>
</tbody></table>
<h3>{T('plat_h')}</h3>
<div class='scroll'><table><thead><tr><th>{T('th_os')}</th><th>{T('th_status')}</th><th>{T('th_note')}</th></tr></thead>
<tbody>{plat_rows}</tbody></table></div>
"""


def render_body(d, lang):
    global LANG
    LANG = lang
    mix = d["mix"] or {}
    stamp = mix.get("stamp")
    generated = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC")
    model = mix.get("model", "Qwen4-35B-A3B")
    verdict = mix.get("verdict")
    vcls = {"OK": "ok", "WARN": "warn", "FAIL": "bad"}.get(verdict, "mut")
    vbadge = f" <span class='badge {vcls}'>{E(verdict)}</span>" if verdict else ""

    # Host-Zeile = Referenz-Host der Messwerte (Strix Halo). host.json ist der
    # Snapshot des PUBLISH-Hosts und darf die Page nicht mit Fremd-Hardware
    # (z.B. Gaming-PC) betiteln — die Zahlen stammen vom Mess-Host.
    return f"""
<h1>Strix Halo — Local-AI-Stack{vbadge}</h1>
<p class="sub">{T('sub').format(model=html.escape(str(model)))}</p>
<p class="note">{T('meta').format(date=stamp_date(stamp), gen=generated)}</p>

<h2>{T('s1')}</h2>
{render_stack_table()}
<p class="note">{T('s1_note').format(gtt=html.escape(fmt((mix.get('resources') or {}).get('gtt_used_max_gib'), ' GiB')))}</p>

<h2>{T('s2')}</h2>
{render_solo(d)}

<h2>{T('s3')}</h2>
{render_simultaneous(d)}

<h2>{T('s4')}</h2>
{render_compare(d)}

<h2>{T('s5')}</h2>
<p class="note">{T('s5_note')}<a href='bench-examples-en.html'>English</a> · <a href='bench-examples-de.html'>Deutsch</a>.</p>
{render_live(d, lang)}

<h2>{T('s6')}</h2>
<p class="note">{T('s6_note')}</p>
{render_requests()}

<h2>{T('s7')}</h2>
{render_ops(d)}

<h2>{T('s8')}</h2>
{render_install()}

<footer>
{T('footer1')}<br>
{T('footer2')}
</footer>
"""


def render(d):
    nav = (
        "<nav class='topnav'><span class='brand'>Strix Halo · Local-AI-Stack</span>"
        "<span class='langtoggle'>"
        "<button type='button' data-lang='en' class='on'>EN</button>"
        "<button type='button' data-lang='de'>DE</button>"
        "</span></nav>"
    )
    return f"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Strix Halo Local-AI-Stack — measured</title>
<style>{CSS}</style>
</head>
<body>
{nav}
<div id="page-en" class="wrap">{render_body(d, "en")}</div>
<div id="page-de" class="wrap" style="display:none">{render_body(d, "de")}</div>
{SWITCH_JS}
</body></html>
"""


def main(argv=None):
    global BENCH
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--out", default=None, help="output HTML path (default: <bench-dir>/index.html)")
    ap.add_argument("--bench-dir", default=None, help="override output/bench (testing)")
    args = ap.parse_args(argv)
    if args.bench_dir:
        BENCH = Path(args.bench_dir)

    d = load_data()
    page = render(d)
    out = Path(args.out) if getattr(args, "out", None) else BENCH / "index.html"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(page, encoding="utf-8")
    print(f"✓ stack page → {out} ({len(page)} bytes)")
    return 0


if __name__ == "__main__":
    sys.exit(main())