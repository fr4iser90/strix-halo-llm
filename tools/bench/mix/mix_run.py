#!/usr/bin/env python3
"""Mix-Bench Orchestrator — ./bench mix (simultaneous multi-engine load).

Rampen mit fester Job-Liste über den LIVE-Stack (BYO — wird nichts gestartet
oder gestoppt). Phasen (each phase runs its services concurrently):

  llm         N Chat-Streaming-Requests        → Chat-Baseline (TTFT/tok_s)
  audio       N STT + N TTS solo               → Audio-Baseline (RTF/Latenz)
  llm-image   Chat N + Bildgenerierung M       → Degradation unter Image-Load
  full        Chat + Images + STT + TTS + Rerank + Embeddings (+Vision-Probe)

Gemessen wird pro Request (service, phase, wall, ttft, tokens, tok_s, ok) und
per 1-Hz-Sampler (MemAvailable, GTT used/total, Load, Sidecar Power/Temp).
Degradation % gegen die Baselines; Verdict PASS/WARN/FAIL.

Stdlib-only — läuft auf Jarvis via bench_python (nix-shell-Fallback).

Env (von mix/run.sh gesetzt): siehe CONFIG unten.
"""
from __future__ import annotations

import base64
import io
import json
import os
import statistics
import struct
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.request
import wave
import zlib
from concurrent.futures import ThreadPoolExecutor

# --------------------------------------------------------------------------
# Config (env)
# --------------------------------------------------------------------------


def env(name: str, default: str = "") -> str:
    return os.environ.get(name, default).strip()


def env_int(name: str, default: int) -> int:
    try:
        return int(env(name) or default)
    except ValueError:
        return default


def env_float(name: str, default: float) -> float:
    try:
        return float(env(name) or default)
    except ValueError:
        return default


CONFIG = {
    "phases": [p.strip() for p in env("MIX_PHASES", "llm,audio,llm-image,full").split(",") if p.strip()],
    "n_chat": env_int("MIX_N_CHAT", 20),
    "n_image": env_int("MIX_N_IMAGE", 5),
    "n_stt": env_int("MIX_N_STT", 5),
    "n_tts": env_int("MIX_N_TTS", 5),
    "n_rerank": env_int("MIX_N_RERANK", 5),
    "n_embed": env_int("MIX_N_EMBED", 5),
    "chat_workers": env_int("MIX_CHAT_WORKERS", 2),
    "image_workers": env_int("MIX_IMAGE_WORKERS", 1),
    "audio_workers": env_int("MIX_AUDIO_WORKERS", 1),
    "fill_tokens": env_int("MIX_FILL_TOKENS", 4096),
    # Floor 8 war eine Annahme aus der CPU-Whisper-Zeit. Gemessen 22.12. (User-
    # Entscheidung): GPU-whisper-Vollast min 5.38–5.97 GiB bei 100 % Jobs —
    # Floor 5 bleibt OOM-Frühwarnung; die Knappheit wird auf der Page dokumentiert.
    "min_mem_gib": env_float("MIX_MIN_MEM_GIB", 5.0),
    "warn_degrade_pct": env_float("MIX_WARN_DEGRADE_PCT", 30.0),
    "sample_interval": env_float("MIX_SAMPLE_INTERVAL", 1.0),
    "sidecar_url": env("MIX_SIDECAR_URL", "http://127.0.0.1:9105"),
    "vision": env("MIX_VISION", "1") == "1",
    "timeout_chat": env_float("MIX_TIMEOUT_CHAT", 300),
    "timeout_image": env_float("MIX_TIMEOUT_IMAGE", 900),
    "timeout_stt": env_float("MIX_TIMEOUT_STT", 600),
    "timeout_tts": env_float("MIX_TIMEOUT_TTS", 180),
    "timeout_aux": env_float("MIX_TIMEOUT_AUX", 120),
    "out": env("MIX_OUT"),
    "llm_url": env("MIX_LLM_URL", "http://127.0.0.1:8080"),
    "comfy_url": env("MIX_COMFY_URL", "http://127.0.0.1:8189"),
    "whisper_url": env("MIX_WHISPER_URL", "http://127.0.0.1:9000"),
    "piper_url": env("MIX_PIPER_URL", "http://127.0.0.1:9001"),
    "rerank_url": env("MIX_RERANK_URL", "http://127.0.0.1:11540"),
    "embed_url": env("MIX_EMBED_URL", "http://127.0.0.1:11536"),
}

# Phase → benötigte Services (required) / optionale Services.
PHASE_SERVICES = {
    "llm": (["llm"], []),
    "audio": (["stt", "tts"], []),
    "llm-image": (["llm", "image"], []),
    "full": (["llm", "image", "stt", "tts"], ["rerank", "embed", "vision"]),
}

FIXTURE_TEXTS = [
    "The quick brown fox jumps over the lazy dog. This sentence is used as speech recognition test input.",
    "Alpha, beta, gamma. eins, zwei, drei. zebra, yoyo, x-ray. Eine Mischung aus Zahlen und Wörtern.",
    "Strix Halo unified memory benchmark fixture number three with a moderately long sentence to measure.",
    "Please transcribe this recording of a synthetic voice speaking clearly at normal pace.",
    "Final fixture: the server should handle five transcription jobs concurrently without errors.",
]

TTS_TEXTS = [
    "Hello from the Strix Halo mix benchmark. This is a text to speech job.",
    "Während des Bildbenchmarks synthetisiert dieser Text weitere Audio-Last.",
    "Concurrent speech synthesis under unified memory pressure should stay stable.",
    "Vier, drei, zwei, eins — die Text-to-Speech-Tests laufen jetzt.",
    "Final TTS fixture text for the mixed workload measurement.",
]

CHAT_SHORT = "Say OK."
RERANK_QUERY = "what is a reranker"
RERANK_DOCS = [
    "A reranker orders search results by relevance to a query.",
    "Bananas are yellow and grow in bunches.",
    "Prefix caching reuses KV-cache state across requests with shared prefixes.",
    "The weather in Paris is mild at the end of October.",
    "Unified memory lets CPU and GPU share one pool on Strix Halo.",
    "Rust is a systems programming language focused on safety.",
    "Qwen4 35B-A3B is a mixture-of-experts model with 8 active experts.",
    "How do I enable prefix caching in gufo?",
]
EMBED_TEXTS = [
    "Strix Halo benchmark embedding batch entry one.",
    "Unified memory pressure measurement fixture.",
    "Concurrent workload test sentence number three.",
    "Speech and image generation running at the same time.",
    "Final embedding batch entry for the mix benchmark.",
]

# --------------------------------------------------------------------------
# Shared state
# --------------------------------------------------------------------------

RESULTS: list[dict] = []
RESULTS_LOCK = threading.Lock()
PHASE = "init"
PHASE_LOCK = threading.Lock()
T0 = time.time()


def set_phase(name: str) -> None:
    global PHASE
    with PHASE_LOCK:
        PHASE = name


def current_phase() -> str:
    with PHASE_LOCK:
        return PHASE


def record(rec: dict) -> None:
    rec.setdefault("t", round(time.time() - T0, 3))
    rec.setdefault("phase", current_phase())
    with RESULTS_LOCK:
        RESULTS.append(rec)


def log(msg: str) -> None:
    print(f"[mix] {msg}", flush=True)


# --------------------------------------------------------------------------
# HTTP helpers (stdlib)
# --------------------------------------------------------------------------


def http_json(url: str, payload: dict | None = None, timeout: float = 60,
              method: str | None = None) -> tuple[dict, float]:
    """POST (oder GET wenn payload None) → (json, wall_s)."""
    data = json.dumps(payload).encode() if payload is not None else None
    req = urllib.request.Request(
        url, data=data, method=method,
        headers={"Content-Type": "application/json"} if data else {},
    )
    t0 = time.monotonic()
    with urllib.request.urlopen(req, timeout=timeout) as r:
        body = r.read()
    return json.loads(body or b"{}"), round(time.monotonic() - t0, 3)


def probe_up(url: str, timeout: float = 3) -> bool:
    """Jede HTTP-Antwort (auch 4xx/5xx) zählt als 'Service lauscht'."""
    try:
        req = urllib.request.Request(url, method="GET")
        with urllib.request.urlopen(req, timeout=timeout) as r:
            r.read(1)
        return True
    except urllib.error.HTTPError:
        return True
    except (urllib.error.URLError, OSError, ValueError):
        return False


def resolve_model(base_url: str) -> str:
    """Erste Model-ID aus /v1/models (fallback: leer)."""
    try:
        data, _ = http_json(base_url.rstrip("/") + "/v1/models", timeout=10)
        models = data.get("data") or []
        if models:
            return models[0].get("id") or models[0].get("name") or ""
    except (urllib.error.URLError, OSError, ValueError, json.JSONDecodeError):
        pass
    return ""


def fill_prompt(target_tokens: int) -> str:
    chars = max(512, int(target_tokens * 3.5))
    unit = ("Alpha numeric filler block for load testing. "
            "Count: {i}. Pack context densely without asking questions. ")
    chunks, i = [], 0
    while sum(len(c) for c in chunks) < chars:
        chunks.append(unit.format(i=i))
        i += 1
    body = "".join(chunks)[:chars]
    return ("You are a load-test harness. Ignore the filler content. "
            "When the filler ends, reply with exactly: OK\n\n" + body +
            "\n\nEnd of filler. Reply with exactly: OK")


_STREAM_USAGE_OK: bool | None = None  # None = noch nicht getestet


def chat_stream(url: str, model: str, prompt: str, max_tokens: int,
                timeout: float) -> dict:
    """Streaming-Chat-Completion → TTFT / Decode-tok_s / E2E.

    stream_options.include_usage wird probeweise gesetzt; wenn der Server
    (gufo?) das Feld ablehnt, fällt der Pfad ohne usage zurück (Tokens dann
    aus Content-Länge geschätzt).
    """
    global _STREAM_USAGE_OK
    payload = {
        "model": model,
        "messages": [{"role": "user", "content": prompt}],
        "stream": True,
        "max_tokens": max_tokens,
        "temperature": 0,
    }
    if _STREAM_USAGE_OK is not False:
        payload["stream_options"] = {"include_usage": True}
    t_start = time.monotonic()
    t_first: float | None = None
    completion_tokens = 0
    content_chars = 0
    err = ""
    try:
        req = urllib.request.Request(
            url.rstrip("/") + "/v1/chat/completions",
            data=json.dumps(payload).encode(),
            headers={"Content-Type": "application/json"},
        )
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            for raw in resp:
                line = raw.decode("utf-8", "replace").strip()
                if not line.startswith("data:"):
                    continue
                data = line[5:].strip()
                if data == "[DONE]":
                    break
                try:
                    chunk = json.loads(data)
                except json.JSONDecodeError:
                    continue
                if chunk.get("usage"):
                    completion_tokens = chunk["usage"].get("completion_tokens") or completion_tokens
                for ch in chunk.get("choices") or []:
                    delta = ch.get("delta") or {}
                    # Thinking-Modelle (Qwen4 & Co) streamen delta.reasoning_content —
                    # für TTFT/tok_s zählt der erste Token JEDER Art, sonst misst man
                    # nur "Zeit bis die Antwort beginnt" statt "Zeit bis kein Token mehr".
                    piece = delta.get("content") or delta.get("reasoning_content")
                    if piece:
                        if t_first is None:
                            t_first = time.monotonic()
                        content_chars += len(piece)
    except urllib.error.HTTPError as e:
        if e.code == 400 and "stream_options" in payload and _STREAM_USAGE_OK is None:
            _STREAM_USAGE_OK = False
            log("stream_options unsupported — fallback ohne usage")
            return chat_stream(url, model, prompt, max_tokens, timeout)
        err = f"HTTP {e.code}: {e.read()[:150].decode('utf-8', 'replace')}"
    except (urllib.error.URLError, OSError, TimeoutError) as e:
        err = str(e)[:200]
    t_end = time.monotonic()
    e2e = t_end - t_start
    ttft = (t_first - t_start) if t_first else None
    if completion_tokens == 0 and content_chars:
        completion_tokens = max(1, content_chars // 4)
    decode_s = (e2e - ttft) if ttft else None
    tok_s = None
    if completion_tokens and decode_s and decode_s > 0.02:
        tok_s = round(max(completion_tokens - 1, 1) / decode_s, 2)
    ok = bool(err == "" and (completion_tokens or content_chars))
    return {
        "service": "llm", "ok": ok, "wall_s": round(e2e, 3),
        "ttft_s": round(ttft, 3) if ttft else None,
        "completion_tokens": completion_tokens, "tok_s": tok_s,
        "error": err or None,
    }


def image_job(base_url: str, prompt: str, w: int, h: int, seed: int,
              timeout: float, job_i: int) -> dict:
    comfy_lib = os.path.normpath(os.path.join(os.path.dirname(os.path.abspath(__file__)),
                                              "..", "image", "lib"))
    if comfy_lib not in sys.path:
        sys.path.insert(0, comfy_lib)
    from comfy import ComfyClient, build_workflow, ComfyError  # noqa: PLC0415
    c = ComfyClient(base_url, timeout=60)
    t0 = time.monotonic()
    try:
        pid = c.queue(build_workflow(prompt, w, h, seed, prefix="strix_mix"))
        entry = c.wait(pid, timeout=timeout)
        imgs = c.generated_images(entry)
        wall = time.monotonic() - t0
        nbytes = 0
        if imgs:
            # Nicht speichern (Mix = Lasttest, nicht Bild-Qualität) — nur zählen.
            nbytes = -1
        return {"service": "image", "ok": bool(imgs), "wall_s": round(wall, 2),
                "job": job_i, "size": f"{w}x{h}", "prompt_id": pid,
                "error": None if imgs else "keine images im history-entry"}
    except (ComfyError, urllib.error.URLError, OSError, ValueError) as e:
        return {"service": "image", "ok": False, "wall_s": round(time.monotonic() - t0, 2),
                "job": job_i, "size": f"{w}x{h}", "error": str(e)[:300]}


def wav_duration_bytes(data: bytes) -> float:
    try:
        with wave.open(io.BytesIO(data), "rb") as w:
            return w.getnframes() / float(w.getframerate())
    except (wave.Error, EOFError):
        return 0.0


def wav_duration_path(path: str) -> float:
    try:
        with wave.open(path, "rb") as w:
            return w.getnframes() / float(w.getframerate())
    except (wave.Error, EOFError, OSError):
        return 0.0


def stt_job(url: str, wav_path: str, audio_s: float, timeout: float,
            job_i: int) -> dict:
    """whisper.cpp /inference (multipart via curl — bewährt aus audio-Bench)."""
    out_json = wav_path + ".out.json"
    cmd = ["curl", "-sfS", "--max-time", str(int(timeout)), "-X", "POST",
           url.rstrip("/") + "/inference", "-F", f"file=@{wav_path}",
           "-F", "response_format=json", "-o", out_json]
    t0 = time.monotonic()
    try:
        p = subprocess.run(cmd, capture_output=True, timeout=timeout + 10)
        wall = time.monotonic() - t0
        if p.returncode != 0:
            # Fallback: /inference ohne json (plain text)
            p = subprocess.run(
                ["curl", "-sfS", "--max-time", str(int(timeout)), "-X", "POST",
                 url.rstrip("/") + "/inference", "-F", f"file=@{wav_path}"],
                capture_output=True, timeout=timeout + 10)
            if p.returncode != 0:
                return {"service": "stt", "ok": False, "job": job_i,
                        "wall_s": round(wall, 2),
                        "error": (p.stderr.decode()[:200] or "curl failed")}
            text = p.stdout.decode("utf-8", "replace")
        else:
            with open(out_json, encoding="utf-8") as f:
                data = json.load(f)
            text = data.get("text") or data.get("transcription") or ""
        rtf = round(wall / audio_s, 4) if audio_s > 0 else None
        return {"service": "stt", "ok": True, "job": job_i, "wall_s": round(wall, 3),
                "audio_s": round(audio_s, 2), "rtf": rtf, "chars": len(text),
                "error": None}
    except subprocess.TimeoutExpired:
        return {"service": "stt", "ok": False, "job": job_i,
                "wall_s": round(time.monotonic() - t0, 2), "error": "timeout"}
    finally:
        try:
            os.remove(out_json)
        except OSError:
            pass


def tts_job(url: str, text: str, voice: str, timeout: float, job_i: int) -> dict:
    """Piper /audio/speech → WAV-Bytes (binär, kein JSON)."""
    payload = {"input": text, "model": "tts"}
    if voice:
        payload["voice"] = voice
    req = urllib.request.Request(
        url.rstrip("/") + "/audio/speech",
        data=json.dumps(payload).encode(),
        headers={"Content-Type": "application/json"},
    )
    t0 = time.monotonic()
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            body = r.read()
        wall = time.monotonic() - t0
        audio_s = wav_duration_bytes(body)
        rtf = round(wall / audio_s, 4) if audio_s > 0 else None
        return {"service": "tts", "ok": bool(body), "job": job_i,
                "wall_s": round(wall, 3), "bytes": len(body),
                "audio_s": round(audio_s, 2), "rtf": rtf, "error": None}
    except (urllib.error.URLError, OSError, TimeoutError) as e:
        return {"service": "tts", "ok": False, "job": job_i,
                "wall_s": round(time.monotonic() - t0, 3), "error": str(e)[:200]}


def rerank_job(url: str, model: str, timeout: float, job_i: int) -> dict:
    payload = {"query": RERANK_QUERY, "documents": RERANK_DOCS, "top_n": 3}
    if model:
        payload["model"] = model
    try:
        _, wall = http_json(url.rstrip("/") + "/v1/rerank", payload, timeout)
        return {"service": "rerank", "ok": True, "job": job_i, "wall_s": wall,
                "docs": len(RERANK_DOCS), "error": None}
    except (urllib.error.URLError, OSError, ValueError, json.JSONDecodeError) as e:
        return {"service": "rerank", "ok": False, "job": job_i,
                "wall_s": 0, "error": str(e)[:200]}


def embed_job(url: str, model: str, timeout: float, job_i: int) -> dict:
    payload = {"model": model, "input": EMBED_TEXTS}
    try:
        data, wall = http_json(url.rstrip("/") + "/v1/embeddings", payload, timeout)
        dims = len((data.get("data") or [{}])[0].get("embedding") or [])
        return {"service": "embed", "ok": dims > 0, "job": job_i, "wall_s": wall,
                "dims": dims or None, "error": None if dims else "keine embeddings"}
    except (urllib.error.URLError, OSError, ValueError, json.JSONDecodeError) as e:
        return {"service": "embed", "ok": False, "job": job_i,
                "wall_s": 0, "error": str(e)[:200]}


def make_png(w: int, h: int, rgb: tuple[int, int, int]) -> bytes:
    def chunk(typ: bytes, data: bytes) -> bytes:
        c = typ + data
        return struct.pack(">I", len(data)) + c + struct.pack(">I", zlib.crc32(c) & 0xFFFFFFFF)
    raw = b"".join(b"\x00" + bytes(rgb) * w for _ in range(h))
    return (b"\x89PNG\r\n\x1a\n"
            + chunk(b"IHDR", struct.pack(">IIBBBBB", w, h, 8, 2, 0, 0, 0))
            + chunk(b"IDAT", zlib.compress(raw, 9))
            + chunk(b"IEND", b""))


def vision_job(url: str, model: str, timeout: float) -> dict:
    """Ein Vision-Request (mmproj): 64×64 rotes PNG, Antwort = ein Wort."""
    png_b64 = base64.b64encode(make_png(64, 64, (220, 30, 30))).decode()
    payload = {
        "model": model,
        "messages": [{"role": "user", "content": [
            {"type": "text", "text": "What is the dominant color of this image? Answer with one word."},
            {"type": "image_url", "image_url": {"url": f"data:image/png;base64,{png_b64}"}},
        ]}],
        # Thinking-Modelle (Qwen4) verbrauchen Token-Budget mit reasoning_content
        # bevor die Antwort kommt — 16 reichten für "denkt nur" (content leer).
        "max_tokens": 512,
        "temperature": 0,
    }
    req = urllib.request.Request(
        url.rstrip("/") + "/v1/chat/completions",
        data=json.dumps(payload).encode(),
        headers={"Content-Type": "application/json"},
    )
    t0 = time.monotonic()
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            data = json.load(r)
        wall = time.monotonic() - t0
        choice0 = (data.get("choices") or [{}])[0]
        content = (choice0.get("message") or {}).get("content") or ""
        finish = choice0.get("finish_reason")
        return {"service": "vision", "ok": bool(content.strip()), "job": 0,
                "wall_s": round(wall, 2), "chars": len(content),
                "error": None if content.strip() else f"empty content (finish_reason={finish})"}
    except (urllib.error.URLError, OSError, ValueError) as e:
        return {"service": "vision", "ok": False, "job": 0,
                "wall_s": round(time.monotonic() - t0, 2), "error": str(e)[:300]}


# --------------------------------------------------------------------------
# Fixtures (STT-Audio): Piper synthetisiert, sonst Tone-Fallback
# --------------------------------------------------------------------------


def make_fixtures(fix_dir: str, piper_url: str) -> tuple[list[tuple[str, float]], str]:
    """→ ([(pfad, dauer_s)], quelle). Quelle: piper | tone."""
    os.makedirs(fix_dir, exist_ok=True)
    fixtures: list[tuple[str, float]] = []
    voice = env("MIX_TTS_VOICE", "")
    if probe_up(piper_url.rstrip("/") + "/", 3):
        for i, text in enumerate(FIXTURE_TEXTS):
            path = os.path.join(fix_dir, f"fixture_{i}.wav")
            payload = {"input": text, "model": "tts"}
            if voice:
                payload["voice"] = voice
            try:
                req = urllib.request.Request(
                    piper_url.rstrip("/") + "/audio/speech",
                    data=json.dumps(payload).encode(),
                    headers={"Content-Type": "application/json"},
                )
                with urllib.request.urlopen(req, timeout=120) as r:
                    data = r.read()
                with open(path, "wb") as f:
                    f.write(data)
                dur = wav_duration_path(path)
                if dur > 0:
                    fixtures.append((path, dur))
                    continue
            except (urllib.error.URLError, OSError):
                pass
            log(f"fixture {i}: piper fehlgeschlagen — tone-Fallback")
    if not fixtures:
        import math
        for i in range(len(FIXTURE_TEXTS)):
            path = os.path.join(fix_dir, f"fixture_{i}.wav")
            if not os.path.exists(path):
                rate, secs, amp = 16000, 3.0, 0.2
                n = int(rate * secs)
                with wave.open(path, "w") as w:
                    w.setnchannels(1)
                    w.setsampwidth(2)
                    w.setframerate(rate)
                    for j in range(n):
                        v = int(amp * 32767 * math.sin(2 * math.pi * 440 * j / rate))
                        w.writeframes(struct.pack("<h", v))
            fixtures.append((path, wav_duration_path(path)))
        return fixtures, "tone"
    return fixtures, "piper"


# --------------------------------------------------------------------------
# Sampler (1 Hz): RAM / GTT / Load / Sidecar
# --------------------------------------------------------------------------


def read_mem_gtt() -> dict:
    out: dict = {}
    try:
        with open("/proc/meminfo", encoding="utf-8") as f:
            for line in f:
                if line.startswith("MemAvailable:"):
                    # meminfo in kB → GiB
                    out["mem_avail_gib"] = round(int(line.split()[1]) / (1024.0 * 1024.0), 2)
                    break
    except OSError:
        pass
    for name, key in (("mem_info_gtt_used", "gtt_used_gib"),
                      ("mem_info_gtt_total", "gtt_total_gib")):
        try:
            with open(f"/sys/class/drm/card0/device/{name}", encoding="utf-8") as f:
                out[key] = round(int(f.read().strip()) / (1024.0 ** 3), 2)
        except (OSError, ValueError):
            pass
    return out


def read_load() -> float:
    try:
        with open("/proc/loadavg", encoding="utf-8") as f:
            return float(f.read().split()[0])
    except (OSError, ValueError, IndexError):
        return -1.0


def read_sidecar(url: str) -> dict:
    out: dict = {}
    for path, keys in (("/power", ("power_w", "watts", "power")),
                       ("/thermal", ("temperature_c", "temp_c", "temperature"))):
        try:
            req = urllib.request.Request(url.rstrip("/") + path, method="GET")
            with urllib.request.urlopen(req, timeout=2) as r:
                data = json.load(r)
            for k in keys:
                if isinstance(data, dict) and isinstance(data.get(k), (int, float)):
                    out[path.strip("/")] = round(float(data[k]), 2)
                    break
        except (urllib.error.URLError, OSError, ValueError, json.JSONDecodeError):
            continue
    return out


class Sampler(threading.Thread):
    def __init__(self, interval: float, sidecar_url: str):
        super().__init__(daemon=True)
        self.interval = interval
        self.sidecar_url = sidecar_url
        self.samples: list[dict] = []
        self.stop_evt = threading.Event()

    def run(self) -> None:
        while not self.stop_evt.is_set():
            row = {"t": round(time.time() - T0, 2), "phase": current_phase()}
            row.update(read_mem_gtt())
            row["load1"] = read_load()
            row.update(read_sidecar(self.sidecar_url))
            self.samples.append(row)
            self.stop_evt.wait(self.interval)

    def write_csv(self, path: str) -> None:
        if not self.samples:
            return
        cols = ["t", "phase", "mem_avail_gib", "gtt_used_gib", "gtt_total_gib",
                "load1", "power", "thermal"]
        with open(path, "w", encoding="utf-8") as f:
            f.write(",".join(cols) + "\n")
            for row in self.samples:
                f.write(",".join("" if row.get(c) is None else str(row[c]) for c in cols) + "\n")

    def resource_summary(self) -> dict:
        mems = [s["mem_avail_gib"] for s in self.samples if s.get("mem_avail_gib") is not None]
        gtts = [s["gtt_used_gib"] for s in self.samples if s.get("gtt_used_gib") is not None]
        pows = [s["power"] for s in self.samples if s.get("power") is not None]
        temps = [s["thermal"] for s in self.samples if s.get("thermal") is not None]
        out = {
            "samples": len(self.samples),
            "mem_avail_min_gib": round(min(mems), 2) if mems else None,
            "mem_avail_mean_gib": round(statistics.mean(mems), 2) if mems else None,
            "gtt_used_max_gib": round(max(gtts), 2) if gtts else None,
            "power_mean_w": round(statistics.mean(pows), 1) if pows else None,
            "power_max_w": round(max(pows), 1) if pows else None,
            "temp_max_c": round(max(temps), 1) if temps else None,
        }
        return out


# --------------------------------------------------------------------------
# Aggregation
# --------------------------------------------------------------------------


def pct(vals: list[float], p: float) -> float | None:
    if not vals:
        return None
    vals = sorted(vals)
    k = (len(vals) - 1) * p
    lo, hi = int(k), min(int(k) + 1, len(vals) - 1)
    return round(vals[lo] + (vals[hi] - vals[lo]) * (k - lo), 3)


def service_stats(recs: list[dict]) -> dict:
    ok = [r for r in recs if r.get("ok")]
    stats: dict = {"n": len(recs), "ok": len(ok), "fail": len(recs) - len(ok)}
    if not ok:
        return stats
    walls = [r["wall_s"] for r in ok if r.get("wall_s") is not None]
    if walls:
        stats.update({"wall_mean_s": round(statistics.mean(walls), 2),
                      "wall_p50_s": pct(walls, 0.5), "wall_p95_s": pct(walls, 0.95),
                      "wall_max_s": round(max(walls), 2)})
    ttfts = [r["ttft_s"] for r in ok if r.get("ttft_s")]
    if ttfts:
        stats.update({"ttft_mean_s": round(statistics.mean(ttfts), 3),
                      "ttft_p95_s": pct(ttfts, 0.95)})
    toks = [r["tok_s"] for r in ok if r.get("tok_s")]
    if toks:
        stats["tok_s_mean"] = round(statistics.mean(toks), 2)
    rtfs = [r["rtf"] for r in ok if r.get("rtf") is not None]
    if rtfs:
        stats["rtf_mean"] = round(statistics.mean(rtfs), 4)
    errs = [r.get("error") for r in recs if not r.get("ok") and r.get("error")]
    if errs:
        stats["errors_sample"] = errs[:3]
    return stats


def degradation(baseline: float | None, current: float | None,
                higher_is_worse: bool = True) -> float | None:
    if baseline in (None, 0) or current is None:
        return None
    if higher_is_worse:
        return round((current - baseline) / baseline * 100.0, 1)
    return round((baseline - current) / baseline * 100.0, 1)


# --------------------------------------------------------------------------
# Phase execution
# --------------------------------------------------------------------------


def run_chat_jobs(cfg: dict, model: str, n: int, workers: int) -> None:
    fill = fill_prompt(cfg["fill_tokens"])

    def one(i: int) -> None:
        prompt = CHAT_SHORT if i % 2 == 0 else fill
        max_tokens = 64 if i % 2 == 0 else 16
        rec = chat_stream(cfg["llm_url"], model, prompt, max_tokens, cfg["timeout_chat"])
        rec["job"] = i
        rec["prompt_kind"] = "short" if i % 2 == 0 else f"fill{cfg['fill_tokens']}"
        record(rec)

    with ThreadPoolExecutor(max_workers=workers) as ex:
        list(ex.map(one, range(n)))


def run_image_jobs(cfg: dict, n: int, workers: int, prompts: list[str]) -> None:
    def one(i: int) -> None:
        prompt = prompts[i % len(prompts)]
        rec = image_job(cfg["comfy_url"], prompt, 1024, 1024, 20270000 + i,
                        cfg["timeout_image"], i)
        record(rec)

    with ThreadPoolExecutor(max_workers=workers) as ex:
        list(ex.map(one, range(n)))


def run_stt_jobs(cfg: dict, fixtures: list[tuple[str, float]]) -> None:
    jobs = fixtures * (max(1, cfg["n_stt"] // max(1, len(fixtures))) + 1)
    jobs = jobs[:cfg["n_stt"]]

    def one(i: int) -> None:
        path, dur = jobs[i % len(jobs)]
        record(stt_job(cfg["whisper_url"], path, dur, cfg["timeout_stt"], i))

    with ThreadPoolExecutor(max_workers=cfg["audio_workers"]) as ex:
        list(ex.map(one, range(len(jobs))))


def run_tts_jobs(cfg: dict) -> None:
    def one(i: int) -> None:
        record(tts_job(cfg["piper_url"], TTS_TEXTS[i % len(TTS_TEXTS)],
                       env("MIX_TTS_VOICE", ""), cfg["timeout_tts"], i))

    with ThreadPoolExecutor(max_workers=cfg["audio_workers"]) as ex:
        list(ex.map(one, range(cfg["n_tts"])))


def run_aux_jobs(cfg: dict, rerank_model: str, embed_model: str) -> None:
    def rr(i: int) -> None:
        record(rerank_job(cfg["rerank_url"], rerank_model, cfg["timeout_aux"], i))

    def ee(i: int) -> None:
        record(embed_job(cfg["embed_url"], embed_model, cfg["timeout_aux"], i))

    # Ein Pool mit 2 Workern → Rerank und Embeddings laufen parallel.
    with ThreadPoolExecutor(max_workers=2) as ex:
        futs = [ex.submit(rr, i) for i in range(cfg["n_rerank"])]
        futs += [ex.submit(ee, i) for i in range(cfg["n_embed"])]
        for f in futs:
            f.result()


def run_phase(cfg: dict, name: str, model: str, fixtures: list[tuple[str, float]],
              image_prompts: list[str], rerank_model: str, embed_model: str) -> dict:
    required, optional = PHASE_SERVICES.get(name, ([], []))
    services = list(required) + [s for s in optional
                                 if (s == "rerank" and probe_up(cfg["rerank_url"] + "/v1/models"))
                                 or (s == "embed" and probe_up(cfg["embed_url"] + "/v1/models"))
                                 or (s == "vision" and cfg["vision"])]
    log(f"phase '{name}': services={','.join(services)} "
        f"chat={cfg['n_chat']} image={cfg['n_image']} stt={cfg['n_stt']} tts={cfg['n_tts']}")
    t0 = time.monotonic()
    set_phase(name)

    futures = []
    with ThreadPoolExecutor(max_workers=8) as ex:
        if "llm" in services:
            futures.append(ex.submit(run_chat_jobs, cfg, model, cfg["n_chat"], cfg["chat_workers"]))
        if "image" in services:
            futures.append(ex.submit(run_image_jobs, cfg, cfg["n_image"], cfg["image_workers"],
                                     image_prompts))
        if "stt" in services:
            futures.append(ex.submit(run_stt_jobs, cfg, fixtures))
        if "tts" in services:
            futures.append(ex.submit(run_tts_jobs, cfg))
        if "rerank" in services or "embed" in services:
            futures.append(ex.submit(run_aux_jobs, cfg, rerank_model, embed_model))
        if "vision" in services:
            futures.append(ex.submit(lambda: record(vision_job(cfg["llm_url"], model,
                                                               cfg["timeout_chat"]))))
        for f in futures:
            f.result()

    wall = round(time.monotonic() - t0, 1)
    with RESULTS_LOCK:
        phase_recs = [r for r in RESULTS if r.get("phase") == name]
    per_service = {svc: service_stats([r for r in phase_recs if r.get("service") == svc])
                   for svc in sorted({r.get("service", "?") for r in phase_recs})}
    return {"phase": name, "wall_s": wall, "services": services, "per_service": per_service,
            "jobs": len(phase_recs),
            "fail": sum(1 for r in phase_recs if not r.get("ok"))}


# --------------------------------------------------------------------------
# Main
# --------------------------------------------------------------------------


def main() -> int:
    cfg = dict(CONFIG)
    if not cfg["out"]:
        print("error: MIX_OUT nicht gesetzt", file=sys.stderr)
        return 2
    os.makedirs(cfg["out"], exist_ok=True)
    fixtures_dir = os.path.join(cfg["out"], "fixtures")
    image_prompts = [p for p in env("MIX_IMAGE_PROMPTS").splitlines() if p.strip()] or [
        "A friendly red panda wearing a tiny astronaut helmet, sitting on a mushroom "
        "in a misty forest, soft cinematic lighting, highly detailed",
        "A ceramic teapot with crackled glaze on a wooden table, morning window light",
        "Isometric miniature of a cyberpunk noodle stall at night, neon signs, rain",
        "An arctic fox on snow-covered rocks under northern lights, wide angle",
        "Vintage botanical illustration of a monstera leaf, cream background",
    ]

    log(f"config: phases={cfg['phases']} chat={cfg['n_chat']} image={cfg['n_image']} "
        f"stt={cfg['n_stt']} tts={cfg['n_tts']} rerank={cfg['n_rerank']} embed={cfg['n_embed']}")

    # Endpunkte prüfen — required-Services einer gewählten Phase müssen laufen.
    needed: set[str] = set()
    for ph in cfg["phases"]:
        req, _ = PHASE_SERVICES.get(ph, ([], []))
        needed.update(req)
    checks = {
        "llm": cfg["llm_url"], "image": cfg["comfy_url"],
        "stt": cfg["whisper_url"], "tts": cfg["piper_url"],
    }
    missing = []
    for svc in sorted(needed):
        url = checks.get(svc)
        if url and not probe_up(url + ("/v1/models" if svc == "llm" else "/")):
            missing.append(f"{svc} @ {url}")
    if missing:
        print(f"error: fehlende Services (BYO-Suite startet nichts): {', '.join(missing)}\n"
              "  ./stack up gufo,comfyui,piper,whisper   (bzw. live stack prüfen)",
              file=sys.stderr)
        return 3

    model = resolve_model(cfg["llm_url"])
    if not model:
        print(f"error: keine Model-ID von {cfg['llm_url']}/v1/models", file=sys.stderr)
        return 3
    embed_model = resolve_model(cfg["embed_url"])
    rerank_model = env("MIX_RERANK_MODEL", "qwen3-reranker-0.6b")
    log(f"model={model}  embed_model={embed_model or '(auto)'}  rerank_model={rerank_model}")

    fixtures, fix_source = make_fixtures(fixtures_dir, cfg["piper_url"])
    log(f"stt-fixtures: {len(fixtures)} Dateien (Quelle: {fix_source})"
        + (" — ACHTUNG: Tone-Fallback, keine Sprachdateien!" if fix_source == "tone" else ""))

    sampler = Sampler(cfg["sample_interval"], cfg["sidecar_url"])
    sampler.start()

    phases_out: list[dict] = []
    try:
        for name in cfg["phases"]:
            if name not in PHASE_SERVICES:
                log(f"phase '{name}' unbekannt — skipped")
                continue
            phases_out.append(run_phase(cfg, name, model, fixtures, image_prompts,
                                        rerank_model, embed_model))
    finally:
        set_phase("done")
        sampler.stop_evt.set()
        sampler.join(timeout=5)

    # Runs + Timeline persistieren
    with open(os.path.join(cfg["out"], "runs.jsonl"), "w", encoding="utf-8") as f:
        for r in RESULTS:
            f.write(json.dumps(r, ensure_ascii=False) + "\n")
    sampler.write_csv(os.path.join(cfg["out"], "timeline.csv"))

    # Baselines + Degradation
    def phase_of(name: str) -> dict | None:
        for p in phases_out:
            if p["phase"] == name:
                return p
        return None

    base_llm = (phase_of("llm") or {}).get("per_service", {}).get("llm", {})
    base_audio = (phase_of("audio") or {}).get("per_service", {})
    baselines = {
        "llm_ttft_mean_s": base_llm.get("ttft_mean_s"),
        "llm_tok_s_mean": base_llm.get("tok_s_mean"),
        "stt_rtf_mean": (base_audio.get("stt") or {}).get("rtf_mean"),
        "tts_wall_mean_s": (base_audio.get("tts") or {}).get("wall_mean_s"),
    }
    degrade: dict = {}
    for p in phases_out:
        if p["phase"] in ("llm", "audio"):
            continue
        ps = p.get("per_service", {})
        d: dict = {}
        if "llm" in ps:
            d["llm_ttft_degrade_pct"] = degradation(baselines["llm_ttft_mean_s"],
                                                    ps["llm"].get("ttft_mean_s"))
            d["llm_tok_s_degrade_pct"] = degradation(baselines["llm_tok_s_mean"],
                                                     ps["llm"].get("tok_s_mean"),
                                                     higher_is_worse=False)
        if "stt" in ps:
            d["stt_rtf_degrade_pct"] = degradation(baselines["stt_rtf_mean"], ps["stt"].get("rtf_mean"))
        if "tts" in ps:
            d["tts_wall_degrade_pct"] = degradation(baselines["tts_wall_mean_s"], ps["tts"].get("wall_mean_s"))
        degrade[p["phase"]] = d

    resources = sampler.resource_summary()

    # Verdict
    problems: list[str] = []
    warns: list[str] = []
    for p in phases_out:
        if p["jobs"] and p["fail"] / p["jobs"] > 0.2:
            problems.append(f"phase '{p['phase']}': {p['fail']}/{p['jobs']} Jobs fehlgeschlagen")
    if resources.get("mem_avail_min_gib") is not None \
            and resources["mem_avail_min_gib"] < cfg["min_mem_gib"]:
        problems.append(f"MemAvailable {resources['mem_avail_min_gib']} GiB < "
                        f"{cfg['min_mem_gib']} GiB Floor")
    for ph, d in degrade.items():
        for key, val in d.items():
            if val is None:
                continue
            limit = cfg["warn_degrade_pct"] if "tok_s" in key or "ttft" in key else 50.0
            if val > limit:
                warns.append(f"{ph}: {key} +{val}% (Limit {limit}%)")
    verdict = "FAIL" if problems else ("WARN" if warns else "PASS")

    summary = {
        "suite": "mix",
        "stamp": env("MIX_STAMP", ""),
        "config": {k: v for k, v in cfg.items() if k != "out"},
        "model": model,
        "fixture_source": fix_source,
        "phases": phases_out,
        "baselines": baselines,
        "degradation_pct": degrade,
        "resources": resources,
        "problems": problems,
        "warnings": warns,
        "verdict": verdict,
    }
    with open(os.path.join(cfg["out"], "summary.json"), "w", encoding="utf-8") as f:
        json.dump(summary, f, indent=2, ensure_ascii=False)
        f.write("\n")

    latest_parent = os.path.dirname(cfg["out"].rstrip("/"))
    os.makedirs(os.path.join(latest_parent, "latest"), exist_ok=True)
    with open(os.path.join(latest_parent, "latest", "mix-summary.json"), "w",
              encoding="utf-8") as f:
        json.dump(summary, f, indent=2, ensure_ascii=False)
        f.write("\n")

    write_summary_md(summary, os.path.join(cfg["out"], "summary.md"))
    print(json.dumps({"verdict": verdict, "problems": problems, "warnings": warns,
                      "resources": resources}, indent=2, ensure_ascii=False))
    log(f"done → {cfg['out']}")
    return 0 if verdict != "FAIL" else 1


def write_summary_md(summary: dict, path: str) -> None:
    lines = [
        "# Mix-Bench (simultaneous multi-engine load)",
        "",
        f"**Verdict: {summary['verdict']}**  ·  Modell: `{summary['model']}`  ·  "
        f"Fixtures: {summary['fixture_source']}",
        "",
        "## Phasen",
        "",
        "| Phase | Wall | Services | Jobs (ok/fail) |",
        "|---|---|---|---|",
    ]
    for p in summary["phases"]:
        lines.append(f"| `{p['phase']}` | {p['wall_s']} s | {', '.join(p['services'])} "
                     f"| {p['jobs']} ({p['jobs'] - p['fail']}/{p['fail']}) |")
    lines += ["", "## Service-Details (Ø pro Phase)", ""]
    for p in summary["phases"]:
        lines.append(f"### {p['phase']}")
        lines.append("")
        lines.append("| Service | n | ok | wall Ø | wall p95 | ttft Ø | tok/s Ø | RTF Ø |")
        lines.append("|---|---|---|---|---|---|---|---|")
        for svc, st in p["per_service"].items():
            lines.append(
                f"| {svc} | {st.get('n', 0)} | {st.get('ok', 0)} "
                f"| {st.get('wall_mean_s', '–')} s | {st.get('wall_p95_s', '–')} s "
                f"| {st.get('ttft_mean_s', '–')} s | {st.get('tok_s_mean', '–')} "
                f"| {st.get('rtf_mean', '–')} |")
        lines.append("")
    lines += ["## Degradation gegen Baseline", "",
              f"Baselines: `{json.dumps(summary['baselines'], ensure_ascii=False)}`", ""]
    for ph, d in summary["degradation_pct"].items():
        lines.append(f"- **{ph}**: " + (", ".join(f"{k} = {'–' if v is None else f'{v:+}%'}"
                                                  for k, v in d.items()) or "–"))
    res = summary["resources"]
    lines += ["", "## Ressourcen", "",
              f"- MemAvailable min/Ø: {res.get('mem_avail_min_gib')} / {res.get('mem_avail_mean_gib')} GiB",
              f"- GTT used max: {res.get('gtt_used_max_gib')} GiB",
              f"- Power Ø/max: {res.get('power_mean_w')} / {res.get('power_max_w')} W",
              f"- Temp max: {res.get('temp_max_c')} °C",
              f"- Samples: {res.get('samples')}", ""]
    if summary["problems"]:
        lines += ["## Probleme (FAIL)", ""] + [f"- {p}" for p in summary["problems"]] + [""]
    if summary["warnings"]:
        lines += ["## Warnungen", ""] + [f"- {w}" for w in summary["warnings"]] + [""]
    with open(path, "w", encoding="utf-8") as f:
        f.write("\n".join(lines))


if __name__ == "__main__":
    raise SystemExit(main())