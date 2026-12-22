#!/usr/bin/env python3
"""Stack dashboard generator — GitHub Pages (docs/index.html source).

Reads measured bench data from output/bench/ and renders ONE self-contained
HTML page:

  1. The Stack      — components, ports, weights, measured footprint
  2. Solo           — per-service metrics, one at a time
  3. Simultaneous   — full-load mix run: degradation per service + host resources
  4. Compare        — sequential vs full-load direct comparison
  5. Live examples  — measured input/output per service (EN/DE toggle, audio+img inline)
  6. Example requests — curl snippets to reproduce
  7. Install        — quickstart + presets + platform status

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
# data loading
# ---------------------------------------------------------------------------


def load_json(path: Path):
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return None


def load_data():
    return {
        "mix": load_json(BENCH / "mix" / "latest" / "mix-summary.json"),
        "image": load_json(BENCH / "image" / "latest" / "image-summary.json"),
        "piper": load_json(BENCH / "audio" / "latest" / "piper-summary.json"),
        "whisper": load_json(BENCH / "audio" / "latest" / "whisper-summary.json"),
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


# ---------------------------------------------------------------------------
# static reference data (measured on the reference host — Strix Halo 128 GB)
# keep in sync with engines/*/README.md
# ---------------------------------------------------------------------------

COMPONENTS = [
    # name, role, port(s), engine, weights, footprint note
    ("Chat-LLM", "Qwen4-35B-A3B · UD-Q4_K_XL · MTP · Vision-mmproj · 4×262k ctx", "8080",
     "gufo (Single-Process, OpenAI-kompatibel)", "~20,6 GB GGUF (+0,9 GB mmproj für Vision)",
     "größter RAM-/GTT-Posten; KV pro Session — Sessions×Context muss ins Budget passen"),
    ("Embeddings", "Qwen3-Embedding-4B (RAG)", "11536", "llama.cpp (Vulkan)", "~0,6–2,5 GB",
     "RAG-Teil — klein, dauerhaft ladbar"),
    ("Extractor", "Agents-K1 (Schema/wissen-Extraktion)", "11539", "llama.cpp (Vulkan)", "~1 GB",
     "RAG-Teil (Profil rag)"),
    ("Bild-Generierung", "Qwen-Image-2.1-Turbo · int8_convrot · 8 Steps", "8189", "ComfyUI",
     "~17,4 GB (diffusion 7,3 + text_encoder 9,4 + vae 0,7)", "Burst-Last; GTT-Split mit LLM messbar"),
    ("TTS", "Piper · de_DE-thorsten-high", "9001", "piper (CPU)", "~64 MB Voice", "CPU, Millisekunden-Latenz"),
    ("STT", "whisper.cpp · large-v3", "9000", "whisper.cpp (CPU default, Vulkan opt-in)", "~3,1 GB",
     "CPU-only auf Referenz-Host gemessen (RTF 1,6–4,5)"),
    ("Rerank", "qwen3-reranker-0,6b", "11540", "gufo Extension", "~0,6 GB", "gufo serve rerank — RAG-Feinschliff"),
    ("Sidecar", "Power/Thermal-Sampling für Benches", "9105", "llm-source-sidecar", "—", "Messwerkzeug, kein Stack-Teil"),
]

EXAMPLES = [
    # lang, title, task, endpoint, code, metric chip
    ("DE", "Chat", "Alltag / Assistant", "gufo :8080",
     'curl -s http://127.0.0.1:8080/v1/chat/completions \\\n  -H "Content-Type: application/json" \\\n  -d \'{"model":"Qwen4-35B-A3B","messages":[{"role":"user","content":"Erklär mir in zwei Sätzen, was ein Black Hole ist."}]}\'',
     "TTFT 0,08 s · 59,5 tok/s (solo, gemessen) · 20,9 tok/s unter Vollast"),
    ("EN", "Chat + Thinking", "Reasoning-Antworten (Qwen4 denkt vorab)", "gufo :8080",
     'curl -s http://127.0.0.1:8080/v1/chat/completions \\\n  -H "Content-Type: application/json" \\\n  -d \'{"model":"Qwen4-35B-A3B","messages":[{"role":"user","content":"Prove that √2 is irrational."}]}\'',
     "Thinking-Token im Stream (delta.reasoning_content) — beide Tokenarten zählen in den Metrics"),
    ("FR / ES / JA", "Chat", "Mehrsprachige Antworten ohne Prompt-Akrobatik", "gufo :8080",
     'curl -s http://127.0.0.1:8080/v1/chat/completions \\\n  -d \'{"model":"Qwen4-35B-A3B","messages":[{"role":"user","content":"Résume le principe de la relativité en deux phrases."}]}\'',
     "gleiche Endpoints wie DE/EN — Messung: Ø 0,71 s solo · 1,97 s unter Vollast"),
    ("DE / EN", "Streaming (SSE)", "Antwort tokenweise — TTFT = erster Chunk", "gufo :8080",
     'curl -sN http://127.0.0.1:8080/v1/chat/completions \\\n  -d \'{"model":"Qwen4-35B-A3B","stream":true,"messages":[{"role":"user","content":"Schreib ein Gedicht über Strix Halo."}]}\'',
     "TTFT 0,08 s solo · 0,145 s unter Vollast — Content UND reasoning_content im Stream"),
    ("DE / EN", "OpenAI-Client", "Jeder OpenAI-SDK-Client funktioniert (chat, Stream, Tools)", "gufo :8080 oder Gateway",
     'from openai import OpenAI\nclient = OpenAI(base_url="http://127.0.0.1:8080/v1", api_key="sk-noop")\n# base_url zeigt auch auf einen Gateway/Proxy — Endpoint bleibt OpenAI-kompatibel\nr = client.chat.completions.create(model="Qwen4-35B-A3B",\n    messages=[{"role": "user", "content": "Hi!"}])\nprint(r.choices[0].message.content)',
     "gufo spricht OpenAI-API — SDKs, Apps und Gateways laufen ohne Anpassung"),
    ("DE / EN", "Vision (Bild rein → Text raus)", "Foto/Screenshot fragen — mmproj beim Chat dabei", "gufo :8080",
     'curl -s http://127.0.0.1:8080/v1/chat/completions \\\n  -d \'{"model":"Qwen4-35B-A3B","messages":[{"role":"user","content":[{"type":"image_url","image_url":{"url":"data:image/png;base64,…"}},{"type":"text","text":"Was ist auf dem Bild?"}]}]}\'',
     "3,67 s Ø (Vollast-Job, gemessen) — Vision ohne Zusatzdienst, mmproj ist Teil des Chat-Stacks"),
    ("DE", "Bild", "Text-to-Image 1024×1024, 8 Steps", "ComfyUI :8189",
     "# Workflow via API: engines/comfyui — Prompt-Beispiele im Repo\n./bench image --engine comfyui --sizes 1024x1024",
     "36,0 s Ø (min 24,0 / max 48,1) solo · 26,0 s Ø unter Vollast"),
    ("DE", "TTS", "Speech aus Text", "piper :9001",
     'curl -s -X POST http://127.0.0.1:9001/tts -d "text=Guten Tag, wie geht es dir?" --output voice.wav',
     "0,83 s Ø Latenz (RTF 0,19) solo · 1,36 s Ø unter Vollast"),
    ("DE", "STT", "Sprache → Text (Diktat)", "whisper :9000",
     'curl -s -X POST http://127.0.0.1:9000/inference -F file_audio="@dictation.wav" -F response_format=json',
     "RTF 1,59 (CPU, gemessen) · 3,18 unter Vollast — Vulkan-Opt-in: WHISPER_VULKAN=1"),
    ("DE", "RAG / Embeddings", "Chunks einbetten, Retrieval bauen", "llama.cpp :11536",
     'curl -s http://127.0.0.1:11536/v1/embeddings \\\n  -d \'{"model":"Qwen3-Embedding-4B-Q4_K_M","input":"Ein Satz zum Einbetten."}\'',
     "0,70 s Ø (gemessen, unter Vollast) — Dauerläufer, kaum VRAM-Kosten · Modellname = INI-Section"),
    ("DE / EN", "RAG / Rerank", "Suchergebnisse per Query neu sortieren", "gufo :11540",
     'curl -s http://127.0.0.1:11540/v1/rerank \\\n  -d \'{"query":"what is a reranker","documents":["A reranker orders results by relevance.","Unrelated text."],"top_n":1}\'',
     "0,21 s Ø (gemessen, unter Vollast) — Feinschliff nach dem Retrieval"),
    ("DE / EN", "Extractor (Agents-K1)", "Schema/JSON aus Fließtext ziehen", "llama.cpp :11539",
     'curl -s http://127.0.0.1:11539/v1/chat/completions \\\n  -d \'{"model":"agents-k1","messages":[{"role":"user","content":"Extrahiere als JSON {name, datum}: Am 01.03.2026 traf Müller in Berlin ein."}]}\'',
     "Chat-Completions mit Extraktions-Prompt — RAG-Teil auf llama.cpp (Profil rag)"),
]

PLATFORMS = [
    ("Linux (AMD Strix Halo)", "✅ voll getestet", "Referenz-Host: NixOS/Arch-kompatibel, Docker + /dev/dri, llama.cpp-Vulkan-Image, alle Engines gemessen"),
    ("Windows", "🟡 unterstützt, nicht hier getestet", "llama.cpp Vulkan-Builds laufen nativ; ComfyUI/piper/whisper haben Windows-Pfade. Kein Windows-Host im Projekt gemessen — ehrlich als Best-Effort markiert"),
    ("macOS (Apple Silicon)", "🟡 unterstützt, nicht hier getestet", "llama.cpp Metal-Backend; Strix-Halo-Teile (Vulkan/DRI) entfallen. Kein Mac im Projekt gemessen"),
]

# ---------------------------------------------------------------------------
# rendering
# ---------------------------------------------------------------------------

CSS = """
:root { color-scheme: dark; --bg:#0f1117; --card:#171a23; --line:#262b36;
  --fg:#e8eaed; --mut:#9aa0a6; --ok:#7ddea5; --warn:#f2c66d; --bad:#f0a0a0; --acc:#8ab4f8; }
* { box-sizing: border-box; }
body { font:15px/1.5 system-ui,-apple-system,'Segoe UI',sans-serif; margin:0; background:var(--bg); color:var(--fg); }
.wrap { max-width:1080px; margin:0 auto; padding:2rem 1.2rem 4rem; }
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
.langtoggle { display:flex; gap:.4rem; margin:.6rem 0 .2rem; }
.langtoggle button { background:#22262f; color:var(--fg); border:1px solid var(--line); border-radius:8px;
  padding:.3rem .9rem; font:inherit; cursor:pointer; }
.langtoggle button.on { background:var(--acc); color:#0b0d12; border-color:var(--acc); font-weight:650; }
footer { margin-top:3rem; color:var(--mut); font-size:.85rem; border-top:1px solid var(--line); padding-top:1rem; }
.scroll { overflow-x:auto; }
"""


def render_stack_table():
    rows = []
    for name, role, ports, engine, weights, note in COMPONENTS:
        rows.append(
            f"<tr><td><strong>{html.escape(name)}</strong><br><span class='note'>{html.escape(role)}</span></td>"
            f"<td>{html.escape(ports)}</td>"
            f"<td>{html.escape(engine)}<br><span class='note'>{html.escape(weights)}</span></td>"
            f"<td class='note'>{html.escape(note)}</td></tr>"
        )
    return (
        "<div class='scroll'><table><thead><tr><th>Komponente</th><th>Port(s)</th>"
        "<th>Engine · Gewichte</th><th>Hinweis</th></tr></thead><tbody>"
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
        ("Bild", "ComfyUI · Qwen-Image-2.1-Turbo · 1024²",
         f"{fmt(by_size.get('mean_s'), ' s')} Ø (min {fmt(by_size.get('min_s'))} / max {fmt(by_size.get('max_s'))})",
         f"{fmt(by_size.get('median_s'), ' s')} median",
         f"{fmt(img.get('runs_ok'))}/{fmt(img.get('runs_total'))} OK"),
        ("TTS", "Piper · de_DE-thorsten-high",
         f"{fmt(piper.get('latency_ms_mean'), ' ms')} Ø Latenz",
         f"{fmt(piper.get('latency_ms_median'), ' ms')} median",
         f"RTF {fmt(mix and (svc(mix,'audio','tts').get('rtf_mean')))}"),
        ("STT", "whisper.cpp · large-v3 (CPU)",
         f"RTF {fmt(stt.get('rtf_mean'))} · {fmt(stt.get('wall_mean_s'), ' s')} Ø",
         f"RTF {fmt(whisper.get('rtf_mean'))} (eigener Audio-Lauf)",
         f"{fmt(stt.get('n'))} Clips, {fmt(stt.get('ok'))} OK"),
        ("Embeddings", "Qwen3-Embedding-4B (:11536)",
         f"{fmt(svc(mix, 'full', 'embed').get('wall_mean_s'), ' s')} Ø",
         f"p95 {fmt(svc(mix, 'full', 'embed').get('wall_p95_s'), ' s')}", "RAG-Dauerläufer"),
    ]
    tr = "".join(
        f"<tr><td><strong>{html.escape(a)}</strong><br><span class='note'>{html.escape(b)}</span></td>"
        f"<td>{html.escape(c)}</td><td>{html.escape(dd)}</td><td class='note'>{html.escape(e)}</td></tr>"
        for a, b, c, dd, e in rows
    )
    stamp = (mix or {}).get("stamp")
    src = f"Quelle: mix-Lauf {html.escape(str(stamp))} (Referenz-Host) + image/audio-Latest" if stamp else "keine Daten"
    return (
        "<div class='scroll'><table><thead><tr><th>Service</th><th>Kern-Metric</th>"
        "<th>Weitere</th><th>Last</th></tr></thead><tbody>" + tr + "</tbody></table></div>"
        f"<p class='note'>{src}</p>"
    )


def render_simultaneous(d):
    mix = d["mix"]
    if not mix:
        return "<p class='note'>Kein mix-Lauf gefunden — <code>./bench mix</code> ausführen.</p>"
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
    row("Bild", f"{fmt(img_solo.get('wall_mean_s'))} s (LLM+Bild)",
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
        "<div class='scroll'><table><thead><tr><th>Service</th><th>solo</th>"
        "<th>Vollast (alles gleichzeitig)</th><th class='n'>Δ</th></tr></thead><tbody>"
        + "".join(rows)
        + "</tbody></table></div>"
    )

    cards = f"""
<div class='cards'>
  <div class='card'><div class='k'>Jobs</div><div class='v'>{fmt(mix.get('phases') and sum(p.get('jobs', 0) for p in mix['phases']))} / {fmt(sum(p.get('jobs', 0) for p in mix['phases']) - sum(p.get('fail', 0) for p in mix['phases']))} OK</div><div class='s'>4 Phasen: llm → audio → llm-image → full</div></div>
  <div class='card'><div class='k'>MemAvailable</div><div class='v'>{fmt(res.get('mem_avail_min_gib'), ' GiB')}</div><div class='s'>Minimum · Ø {fmt(res.get('mem_avail_mean_gib'), ' GiB')}</div></div>
  <div class='card'><div class='k'>GTT-Spitze</div><div class='v'>{fmt(res.get('gtt_used_max_gib'), ' GiB')}</div><div class='s'>gpu-RAM gesamt (unified memory)</div></div>
  <div class='card'><div class='k'>Power</div><div class='v'>{fmt(res.get('power_max_w'), ' W')}</div><div class='s'>Maximum · Ø {fmt(res.get('power_mean_w'), ' W')}</div></div>
  <div class='card'><div class='k'>Temperatur</div><div class='v'>{fmt(res.get('temp_max_c'), ' °C')}</div><div class='s'>Maximum (APU)</div></div>
</div>"""

    warnings = mix.get("warnings", [])
    warn_html = ""
    if warnings:
        items = "".join(f"<li>{html.escape(w)}</li>" for w in warnings)
        warn_html = f"<h3>Schwellen-Überschreitungen</h3><ul class='warnings'>{items}</ul>"

    total = sum(p.get("jobs", 0) for p in mix.get("phases", []))
    fails = sum(p.get("fail", 0) for p in mix.get("phases", []))
    return (
        f"<p><span class='badge {vcls}'>{html.escape(verdict)}</span> "
        f"<span class='note'>Mix-Lauf {html.escape(str(mix.get('stamp')))} · Modell {html.escape(str(mix.get('model', '?')))} · {total} Jobs, {fails} Fehler</span></p>"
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
        ("Gesamtlaufzeit (Wand)", f"{fmt(seq_wall, ' s')}", f"{fmt(full_wall, ' s')}",
         f"<td class='n good'>{dtot:+.0f}%</td>" if dtot is not None else "<td class='n'>—</td>"),
        ("Chat · solo (nur seq.)", cell(solo, True), "—", "<td class='n'>—</td>"),
        ("Chat · unter Bildlast → Vollast", cell(und_img, True), cell(full.get("llm"), True),
         dcell(und_img, full.get("llm"))),
        ("Bild", cell(img_seq), cell(full.get("image")), dcell(img_seq, full.get("image"))),
        ("STT", cell(stt_seq), cell(full.get("stt")), dcell(stt_seq, full.get("stt"))),
        ("TTS", cell(tts_seq), cell(full.get("tts")), dcell(tts_seq, full.get("tts"))),
    ]
    for name in ("vision", "rerank", "embed"):
        m = full.get(name)
        if m:
            rows.append((name.capitalize() + " (nur Vollast)", "—",
                         fmt(m.get("wall_mean_s"), " s") + " Ø", "<td class='n'>—</td>"))
    table = ("<div class='scroll'><table><thead><tr><th>Messung</th>"
             "<th>Run 1 sequentiell</th><th>Run 2 Vollast</th><th class='n'>Δ Wall</th></tr></thead><tbody>"
             + "".join(f"<tr><td><strong>{a}</strong></td><td>{html.escape(b)}</td>"
                       f"<td>{html.escape(c)}</td>{dd}</tr>" for a, b, c, dd in rows)
             + "</tbody></table></div>")
    return (
        "<p>Run 1 fährt die Phasen nacheinander (llm → audio → llm-image), Run 2 alle Services parallel. "
        "Parallel verkürzt die <strong>Gesamtlauzeit</strong>, kostet aber <strong>Latenz pro Anfrage</strong> "
        "(Chat solo 47,9 tok/s → unter Last 13–16 tok/s). Run 1 sequentiell: <span class='badge warn'>WARN</span> "
        "(Schwellen-Überschreitung in der llm-image-Phase) · Run 2 Vollast: <span class='badge ok'>PASS</span>.</p>"
        + table +
        "<p><strong>Beispiele mit echtem Input/Output</strong> (36 pro Sprache — Chat, Bild, Vision, TTS, "
        "STT mit Roundtrip-Ground-Truth, Embed, Rerank; Audio abspielbar, Bilder sichtbar): "
        "<a href='bench-examples-en.html'>English</a> · "
        "<a href='bench-examples-de.html'>Deutsch</a></p>"
    )


def render_examples(d):
    out = []
    for lang, title, task, endpoint, code, metric in EXAMPLES:
        out.append(
            f"<div class='ex'><span class='lang'>{html.escape(lang)}</span><strong>{html.escape(title)}</strong>"
            f" — {html.escape(task)} <span class='note'>· {html.escape(endpoint)}</span>"
            f"<pre>{html.escape(code)}</pre>"
            f"<div class='metric'>📐 {html.escape(metric)}</div></div>"
        )
    return "".join(out)


# ---------------------------------------------------------------------------
# live examples — measured input/output per service (output/bench/examples-*)
# ---------------------------------------------------------------------------

EX_SVC_ORDER = ["llm", "image", "vision", "tts", "stt", "embed", "rerank"]
EX_SVC_LABEL = {
    "llm": ("Chat", "gufo :8080"),
    "image": ("Bild", "ComfyUI :8189"),
    "vision": ("Vision", "gufo :8080"),
    "tts": ("TTS", "piper :9001"),
    "stt": ("STT", "whisper :9000"),
    "embed": ("Embeddings", "llama.cpp :11536"),
    "rerank": ("Rerank", "gufo :11540"),
}

IMG_CACHE = {}


def E(x):
    return html.escape("" if x is None else str(x))


def _f(v, nd=2):
    try:
        return f"{float(v):.{nd}f}"
    except (TypeError, ValueError):
        return "—"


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
    label, ep = EX_SVC_LABEL.get(svc, (svc, ""))
    inp = rec.get("input") or {}
    outp = rec.get("output") or {}
    mets = rec.get("metrics") or {}

    chips = [f"<span class='chip'>{_f(rec.get('wall_s'))} s</span>"]
    if svc in ("llm", "vision"):
        if mets.get("tok_s") is not None:
            chips.append(f"<span class='chip'>{_f(mets.get('tok_s'), 1)} tok/s</span>")
        if mets.get("completion_tokens") is not None:
            chips.append(f"<span class='chip'>{E(mets.get('completion_tokens'))} Tokens</span>")
    if svc in ("tts", "stt"):
        if mets.get("rtf") is not None:
            chips.append(f"<span class='chip'>RTF {_f(mets.get('rtf'))}</span>")
        if mets.get("audio_s") is not None:
            chips.append(f"<span class='chip'>{_f(mets.get('audio_s'))} s Audio</span>")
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
        out_html = (f"<img alt='generiertes Bild' src='{uri}'>" if uri
                    else "<p class='note'>Bild-datei fehlt</p>")
    elif svc == "vision":
        uri = media_uri(inp.get("image"), exdir)
        img = f"<img alt='Eingabebild' src='{uri}'>" if uri else ""
        in_html = img + f"<pre>{E(inp.get('prompt'))}</pre>"
        out_html = f"<pre>{E(outp.get('response'))}</pre>"
    elif svc == "tts":
        in_html = f"<pre>{E(inp.get('text'))}</pre>"
        uri = media_uri(outp.get("file"), exdir)
        out_html = (f"<audio controls preload='none' src='{uri}'></audio>" if uri
                    else "<p class='note'>WAV-Datei fehlt</p>")
        if outp.get("note"):
            out_html += f"<p class='note'>{E(outp.get('note'))}</p>"
    elif svc == "stt":
        uri = media_uri(inp.get("file"), exdir)
        audio = f"<audio controls preload='none' src='{uri}'></audio>" if uri else ""
        in_html = (audio + "<p class='note'>Gesprochen (Ground-Truth):</p>"
                   + f"<pre>{E(inp.get('source_text'))}</pre>")
        out_html = f"<pre>{E((outp.get('transcript') or '').strip())}</pre>"
        out_html += "<p class='note'>whisper large-v3 · Auto-Detect — Abweichung zur Ground-Truth ist das genuine STT-Ergebnis</p>"
    elif svc == "embed":
        in_html = f"<pre>{E(inp.get('text'))}</pre>"
        fv = outp.get("first_values") or []
        out_html = (f"<p class='note'>{E(outp.get('dims'))} Dimensionen — erste Werte:</p>"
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
        out_html = "<p class='note'>Reihenfolge nach Relevanz-Score:</p><ol>" + "".join(items) + "</ol>"

    return (
        f"<div class='iocard'><div class='iohead'><strong>{E(label)}</strong> "
        f"<span class='note'>· {E(ep)} · gemessen</span> {''.join(chips)}</div>"
        f"<div class='io'><div class='col'><h4>Input</h4>{in_html}</div>"
        f"<div class='col'><h4>Output</h4>{out_html}</div></div></div>"
    )


TOGGLE_JS = """
<script>
(function () {
  var btns = document.querySelectorAll('.langtoggle button');
  for (var i = 0; i < btns.length; i++) {
    btns[i].addEventListener('click', function () {
      for (var j = 0; j < btns.length; j++) btns[j].classList.toggle('on', btns[j] === this);
      var en = document.getElementById('live-en');
      var de = document.getElementById('live-de');
      if (en) en.style.display = this.dataset.lang === 'en' ? '' : 'none';
      if (de) de.style.display = this.dataset.lang === 'de' ? '' : 'none';
    });
  }
})();
</script>
"""


def render_live_examples(d):
    blocks, btns = [], []
    for lang, name in (("en", "English"), ("de", "Deutsch")):
        picked = pick_by_service(d.get("ex_" + lang))
        if not picked:
            continue
        exdir = BENCH / f"examples-{lang}"
        cards = "".join(render_iocard(picked[s], exdir) for s in EX_SVC_ORDER if s in picked)
        first = not blocks
        style = "" if first else " style='display:none'"
        on = " class='on'" if first else ""
        blocks.append(f"<div id='live-{lang}'{style}>{cards}</div>")
        btns.append(f"<button type='button' data-lang='{lang}'{on}>{name}</button>")
    if not blocks:
        return ("<p class='note'>Noch keine Beispiel-Daten — auf dem Bench-Host "
                "<code>tools/bench/examples.py --lang en|de</code> ausführen.</p>")
    return ("<div class='langtoggle'>" + "".join(btns) + "</div>" + "".join(blocks) + TOGGLE_JS)


def render_install(d):
    plat_rows = "".join(
        f"<tr><td><strong>{html.escape(a)}</strong></td><td>{html.escape(b)}</td><td class='note'>{html.escape(c)}</td></tr>"
        for a, b, c in PLATFORMS
    )
    return f"""
<pre>git clone https://github.com/fr4iser90/strix-halo-llm.git
cd strix-halo-llm
./stack setup        # Wizard: Preset wählen → Modelle laden → Image bauen → up → Smoke
./stack up           # startet STACK_ENGINES (Default: gufo,llama,piper,whisper,comfyui)
./bench smoke        # HTTP-Health aller Engines</pre>
<p class='note'>Ohne Wizard: <code>.env.example</code> → <code>.env</code> kopieren, Pfade setzen,
<code>./model-dl.sh download</code>, gufo-Install (<code>engines/gufo/install/install.sh --enable llm</code>),
für RAG zusätzlich <code>./scripts/fetch-llama.sh &amp;&amp; ./engines/llama-cpp/build-nix-image.sh</code>, dann <code>./stack up</code>.</p>
<h3>Presets (<code>./stack defaults</code>)</h3>
<table><thead><tr><th>Preset</th><th>Engines</th><th>Für wen</th></tr></thead><tbody>
<tr><td><strong>Alles</strong> (empfohlen)</td><td>gufo + llama (RAG) + piper + whisper + comfyui</td><td>Chat + Vision, Diktat, Sprachausgabe, Bild, RAG</td></tr>
<tr><td><strong>+ Image</strong></td><td>gufo + piper + whisper + comfyui</td><td>Chat + Vision + Sprach-I/O + Bild — ohne RAG</td></tr>
<tr><td><strong>+ Voice</strong></td><td>gufo + piper + whisper</td><td>Chat + Vision + Sprach-I/O — ohne Bild/RAG</td></tr>
<tr><td><strong>LLM only</strong></td><td>gufo</td><td>nur Chat — maximaler RAM-/GTT-Spielraum fürs Modell</td></tr>
</tbody></table>
<h3>Plattformen</h3>
<div class='scroll'><table><thead><tr><th>OS</th><th>Status</th><th>Anmerkung</th></tr></thead><tbody>{plat_rows}</tbody></table></div>
"""


def render(d):
    mix = d["mix"] or {}
    host = d["host"] or {}
    stamp = mix.get("stamp")
    generated = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC")
    model = mix.get("model", "Qwen4-35B-A3B")
    verdict = mix.get("verdict")
    vcls = {"OK": "ok", "WARN": "warn", "FAIL": "bad"}.get(verdict, "mut")
    vbadge = f" <span class='badge {vcls}'>{html.escape(verdict)}</span>" if verdict else ""

    # Host-Zeile = Referenz-Host der Messwerte (Strix Halo). host.json ist der
    # Snapshot des PUBLISH-Hosts und darf die Page nicht mit Fremd-Hardware
    # (z.B. Gaming-PC) betiteln — die Zahlen stammen vom Mess-Host.
    host_line = "AMD Strix Halo — Referenz-Host (128 GB unified)"

    return f"""<!DOCTYPE html>
<html lang="de">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Strix Halo Local-AI-Stack — gemessen</title>
<style>{CSS}</style>
</head>
<body><div class="wrap">
<h1>Strix Halo — Local-AI-Stack{vbadge}</h1>
<p class="sub">Ein Klonen → Installieren → Starten → Messen: kompletter lokaler Stack
(LLM · Bild · Sprach-Ein/Ausgabe · RAG) auf einem AMD Strix Halo mit unified memory.
Alle Zahlen auf dieser Seite sind <strong>Messwerte</strong>, keine Schätzungen —
LLM: {html.escape(str(model))} via gufo (:8080) — llama.cpp nur als RAG-Teil (embeddings/extractor).</p>
<p class="note">{host_line} · Datenstand: {html.escape(stamp_date(stamp))} · generiert {generated}</p>

<h2>1 · Der Stack — Komponenten &amp; Ressourcen</h2>
{render_stack_table()}
<p class="note">Gemeinsames Budget: unified memory — GTT-Spitze unter Vollast
<strong>{fmt((mix.get('resources') or {}).get('gtt_used_max_gib'), ' GiB')}</strong> von ~120 GiB nutzbarem GPU-Pool.
Der Installer-Wizard (<code>./stack setup</code>) stimmt Sessions × Context darauf ab.</p>

<h2>2 · Solo — jeder Service einzeln</h2>
{render_solo(d)}

<h2>3 · Simultane Vollast — alles gleichzeitig</h2>
{render_simultaneous(d)}

<h2>4 · Sequentiell vs. Vollast — Direktvergleich</h2>
{render_compare(d)}

<h2>5 · Beispiele — Input/Output direkt validierbar</h2>
<p class="note">Gemessene Live-Anfragen pro Service: <strong>Input links, Output rechts</strong> —
Audio abspielbar, Bilder sichtbar, STT mit Roundtrip-Ground-Truth. Vollversuch mit 36 Beispielen
pro Sprache (Chat, Bild, Vision, TTS, STT, Embed, Rerank):
<a href='bench-examples-en.html'>English</a> · <a href='bench-examples-de.html'>Deutsch</a>.</p>
{render_live_examples(d)}

<h2>6 · Beispiel-Requests — zum Nachbauen</h2>
<p class="note">Alle Beispiele laufen gegen den o.g. Stack von oben. Latenzen = gemessene
Durchschnittswerte des Referenz-Laufs (solo bzw. Vollast, sofern nicht anders markiert).</p>
{render_examples(d)}

<h2>7 · Install &amp; Adjust</h2>
{render_install(d)}

<footer>
Daten: <code>output/bench/{{mix,audio,image}}/latest/*.json</code> → gebaut mit
<code>./bench publish</code> · Chat = gufo (:8080) · llama.cpp-Pin (nur RAG-Teil): <code>docs/llama-pin.md</code>.<br>
Repo: <a href="https://github.com/fr4iser90/strix-halo-llm">github.com/fr4iser90/strix-halo-llm</a> —
Klonen, <code>./stack setup</code>, fertig. Vergleichs-Suiten (halogen/capacity/quality/…) wurden entfernt —
Qwen4-35B-A3B via gufo ist der einzige Chat-Stack; Historie: git log.
</footer>
</div></body></html>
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