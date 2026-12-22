#!/usr/bin/env python3
"""Live-Beispiele pro Service (>=5) mit gespeichertem Input + Output.

Grundlage für Validierung und Bench-Dashboard: pro Beispiel werden Input und
Output vollständig abgelegt (Text, Audio als WAV, Bild als PNG), damit auf der
Bench-Seite geprüft werden kann, was wirklich reingeht und rausgeht.

Aufruf (auf dem Inferenz-Host, read-only gegen den lokalen Stack):

    python3 tools/bench/examples.py --lang en --out output/bench/examples-en
    python3 tools/bench/examples.py --lang de --only llm,tts

Pro Service: llm 6 · image 5 · vision 5 · tts 5 · stt 5 · embed 5 · rerank 5.
STT-Beispiele sind TTS→Whisper-Roundtrips: das Eingangs-WAV wird per TTS aus
dem Beispielsatz erzeugt, dadurch ist der Ground-Truth-Text gegen das
Transkript prüfbar.
"""
import argparse, base64, json, os, subprocess, sys, time, urllib.request, urllib.error, wave

REPO = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
LLM = os.environ.get("EXAMPLES_LLM_URL", "http://127.0.0.1:8080")
TTS = os.environ.get("EXAMPLES_TTS_URL", "http://127.0.0.1:9001")
STT = os.environ.get("EXAMPLES_STT_URL", "http://127.0.0.1:9000")
COMFY = os.environ.get("EXAMPLES_COMFY_URL", "http://127.0.0.1:8189")
RERANK = os.environ.get("EXAMPLES_RERANK_URL", "http://127.0.0.1:11540")
EMBED = os.environ.get("EXAMPLES_EMBED_URL", "http://127.0.0.1:11536")

DATA = {
    "en": {
        "chat": [
            ("simple", "Chat · simple question",
             "Explain in exactly two sentences what a reranker is in a RAG pipeline.", 200),
            ("thinking", "Chat · logic trap (thinking)",
             "A rooster lays an egg on the ridge of a roof sloped at 30 degrees. "
             "At which angle does the egg roll down?", 400),
            ("stream", "Chat · streaming (SSE)",
             "List five bullet points why unified memory is practical for local LLM inference.", 200),
            ("multi", "Chat · multilingual",
             "Translate the sentence 'The benchmark runs on Strix Halo.' into French, "
             "Japanese and Spanish, one line each.", 120),
            ("code", "Chat · code generation",
             "Write a Python function wav_duration(path) -> float that measures a WAV "
             "file in seconds using the wave module. Code only, no explanation.", 200),
        ],
        "context_text": (
            "The Strix Halo is an AMD APU SoC with 128 GB of unified memory shared between "
            "CPU and GPU. The GPU can map most of that memory through the GTT (Graphics "
            "Translation Table), which is what makes large language models with long contexts "
            "runnable at all on such a machine. GTT limits however define how much of it can "
            "be mapped at the same time. For inference workloads memory bandwidth is the "
            "bottleneck: token generation scales almost linearly with usable bandwidth, while "
            "prompt prefill is compute-bound. Running several sessions in parallel raises "
            "throughput until the slot count or the KV cache limit is reached. A reranker "
            "scores retrieved documents against the query and improves the recall quality of "
            "RAG systems before the hits enter the context window of the chat model. Embedding "
            "models produce dense vectors for documents; a reranker then refines the ranking. "
            "Whisper transcribes audio locally, Piper synthesizes speech, ComfyUI renders "
            "images from prompts."),
        "context_q": "Question: name the two bottlenecks for token generation and prefill in one sentence.",
        "image": [
            ("fox", "A red fox reading a book under a tree in the snow, warm evening light, digital painting"),
            ("lighthouse", "A lighthouse in a storm at dusk, crashing waves, oil painting style"),
            ("city", "Isometric miniature city block with a yellow tram, soft daylight, tilt-shift"),
            ("web", "Macro photograph of a spider web covered in dew drops, morning light"),
            ("cover", "Retro sci-fi book cover from the 1970s, a robot watering a garden, painterly"),
        ],
        "vision": [
            "Describe this image in two sentences.",
            "What is the main subject of this image and where is it?",
            "Infer the time of day and the weather from this image. Answer in one sentence.",
            "Name the artistic style of this image and one detail that supports your answer.",
            "What objects are visible in the foreground? List them.",
        ],
        "stt": [
            "The quick brown fox jumps over the lazy dog.",
            "She sells sea shells by the seashore.",
            "The benchmark measured forty seven tokens per second.",
            "Please restart the inference server after the update completes.",
            "One two three four five six seven eight nine ten.",
        ],
        "tts": [
            "Hello, this is a text to speech example from the Strix Halo stack, measured for the benchmark dashboard.",
            "Memory bandwidth is the bottleneck for token generation, while prefill is compute bound.",
            "She sells sea shells by the seashore.",
            "The meeting starts on March fourteenth, two thousand twenty seven, at nine thirty in the morning.",
            "How are you today? I am doing great, thank you for asking.",
        ],
        "embed": [
            "The Strix Halo shares 128 GB of unified memory between CPU and GPU.",
            "A reranker scores documents against a query before retrieval is passed to the model.",
            "Token generation is bandwidth bound, prompt prefill is compute bound.",
            "Whisper transcribes speech locally without sending audio to the cloud.",
            "Quantization reduces memory use and can speed up decode at a small quality cost.",
        ],
        "rerank": [
            ("what is a reranker", [
                "A reranker is a model that scores query-document relevance after retrieval.",
                "The Strix Halo APU offers 128 GB of unified memory for CPU and GPU.",
                "Whisper.cpp transcribes speech locally on the CPU or GPU.",
                "Prompt prefill is compute-bound, token decode is bandwidth-bound.",
            ]),
            ("memory bandwidth of Strix Halo", [
                "Strix Halo pairs a 16 core Zen 5 CPU with a Radeon 8060S iGPU.",
                "Unified memory lets the iGPU address nearly all system RAM via GTT.",
                "Memory bandwidth caps token generation throughput of local LLMs.",
                "A reranker improves retrieval ranking before the context window.",
            ]),
            ("how to transcribe speech locally", [
                "Whisper.cpp runs speech recognition on local hardware.",
                "Piper synthesizes speech from text with neural voices.",
                "A reranker sorts retrieved documents by relevance.",
                "ComfyUI generates images from text prompts.",
            ]),
            ("text to image on an AMD APU", [
                "ComfyUI with Qwen Image renders images on the Radeon 8060S.",
                "The Strix Halo has 128 GB of unified memory shared with the GPU.",
                "Whisper transcribes audio on the same machine.",
                "Embedding models map text to dense vectors for retrieval.",
            ]),
            ("quantization tradeoffs", [
                "Quantization cuts memory footprint of large models.",
                "Lower precision can speed up decode with minor quality loss.",
                "The Strix Halo fits large models thanks to unified memory.",
                "A reranker refines document ranking after retrieval.",
            ]),
        ],
    },
    "de": {
        "chat": [
            ("simple", "Chat · einfache Frage",
             "Erkläre in genau zwei Sätzen, was ein Reranker in einer RAG-Pipeline ist.", 200),
            ("thinking", "Chat · Logikfalle (Thinking)",
             "Ein Hahn legt auf einem Dachfirst mit 30° Neigung ein Ei. "
             "In welchem Winkel rollt das Ei herunter?", 400),
            ("stream", "Chat · Streaming (SSE)",
             "Nenne in fünf Stichpunkten, warum unified memory für lokale LLM-Inferenz praktisch ist.", 200),
            ("multi", "Chat · mehrsprachig",
             "Übersetze den Satz 'Die Bench läuft auf Strix Halo.' ins Englische, "
             "Französische und Japanische, jeweils eine Zeile.", 120),
            ("code", "Chat · Code-Generierung",
             "Schreibe eine Python-Funktion wav_duration(path) -> float, die eine WAV-Datei "
             "über das wave-Modul in Sekunden misst. Nur Code, keine Erklärung.", 200),
        ],
        "context_text": (
            "Der Strix Halo ist ein APU-SoC von AMD mit 128 GB unified memory, die zwischen CPU "
            "und GPU geteilt wird. Die GPU kann über GTT (Graphics Translation Table) auf den "
            "Großteil des Speichers zugreifen, was große Sprachmodelle mit langem Kontext "
            "überhaupt erst ermöglicht. GTT-Limits begrenzen jedoch, wie viel davon "
            "gleichzeitig gemappt werden darf. Bei Inferenz-Workloads ist die "
            "Speicherbandbreite der Flaschenhals: Token-Generierung skaliert fast linear mit "
            "der nutzbaren Bandbreite, während Prompt-Prefill rechenlastig ist. Mehrere "
            "parallele Sessions erhöhen den Durchsatz, bis die Slot-Anzahl oder das "
            "KV-Cache-Limit greift. Ein Reranker bewertet Dokument-Treffer gegen eine Query "
            "und verbessert die Recall-Qualität von RAG-Systemen, bevor die Treffer ins "
            "Kontextfenster des Chat-Modells gehen. Embedding-Modelle erzeugen dichte Vektoren "
            "für Dokumente, ein Reranker feinen danach das Ranking nach. Whisper transkribiert "
            "Audio lokal, Piper synthetisiert Sprachausgabe, ComfyUI erzeugt Bilder aus Prompts."),
        "context_q": "Frage: Nenne in einem Satz die zwei Flaschenhälse bei Token-Generierung und Prefill.",
        "image": [
            ("fox", "Ein roter Fuchs liest ein Buch unter einem Baum im Schnee, warmes Abendlicht, digitale Malerei"),
            ("lighthouse", "Ein Leuchtturm im Sturm in der Dämmerung, schlagende Wellen, Ölmalerei-Stil"),
            ("city", "Isometrischer Miniatur-Stadtblock mit gelber Straßenbahn, weiches Tageslicht, Tilt-Shift"),
            ("web", "Makroaufnahme eines Spinnennetzes mit Tautropfen, Morgenlicht"),
            ("cover", "Retro-Sci-Fi-Buchcover der 1970er, ein Roboter gießt einen Garten, malerisch"),
        ],
        "vision": [
            "Beschreibe dieses Bild in zwei Sätzen.",
            "Was ist das Hauptmotiv dieses Bildes und wo befindet es sich?",
            "Leite aus dem Bild Tageszeit und Wetter ab. Antworte in einem Satz.",
            "Nenne den Künstlerstil dieses Bildes und ein Detail, das deine Antwort stützt.",
            "Welche Objekte sind im Vordergrund sichtbar? Liste sie auf.",
        ],
        "stt": [
            "Der schnelle braune Fuchs springt über den faulen Hund.",
            "Sie verkauft Muscheln am Meeresstrand.",
            "Die Bench maß siebenundvierzig Tokens pro Sekunde.",
            "Bitte starte den Inferenz-Server neu, sobald das Update fertig ist.",
            "Eins zwei drei vier fünf sechs sieben acht neun zehn.",
        ],
        "tts": [
            "Guten Tag, dies ist ein Sprachausgabe-Beispiel vom Strix Halo Stack, gemessen für das Benchmark Dashboard.",
            "Die Speicherbandbreite ist der Flaschenhals der Token-Generierung, der Prefill rechenlastig.",
            "Fischers Fritz fischt frische Fische, frische Fische fischt Fischers Fritz.",
            "Die Besprechung beginnt am vierzehnten März zweitausendsiebenundzwanzig, um halb zehn.",
            "Wie geht es dir heute? Mir geht es sehr gut, danke der Nachfrage.",
        ],
        "embed": [
            "Der Strix Halo teilt 128 GB unified memory zwischen CPU und GPU.",
            "Ein Reranker bewertet Dokumente gegen eine Query, bevor sie ins Modell gehen.",
            "Token-Generierung ist bandbreitenlimitiert, Prompt-Prefill rechenlimitiert.",
            "Whisper transkribiert Sprache lokal, ohne Audio in die Cloud zu senden.",
            "Quantisierung senkt den Speicherverbrauch und beschleunigt Decode mit kleinem Qualitätsverlust.",
        ],
        "rerank": [
            ("was ist ein reranker", [
                "Ein Reranker ist ein Modell, das Dokument-Treffer gegen eine Query neu bewertet.",
                "Der Strix Halo APU bietet 128 GB unified memory für CPU und GPU.",
                "Whisper.cpp transkribiert Sprache lokal auf CPU oder GPU.",
                "Prompt-Prefill ist rechenlastig, Token-Decode bandbreitenlastig.",
            ]),
            ("speicherbandbreite Strix Halo", [
                "Strix Halo paart eine 16-Core-Zen-5-CPU mit einer Radeon-8060S-iGPU.",
                "Unified memory erlaubt der iGPU den Zugriff auf fast den gesamten System-RAM über GTT.",
                "Die Speicherbandbreite begrenzt den Token-Durchsatz lokaler LLMs.",
                "Ein Reranker verbessert das Retrieval-Ranking vor dem Kontextfenster.",
            ]),
            ("sprache lokal transkribieren", [
                "Whisper.cpp führt Spracherkennung auf lokaler Hardware aus.",
                "Piper synthetisiert Sprachausgabe aus Text mit neuronalen Stimmen.",
                "Ein Reranker sortiert retrievede Dokumente nach Relevanz.",
                "ComfyUI erzeugt Bilder aus Text-Prompts.",
            ]),
            ("text-zu-bild auf einer AMD-APU", [
                "ComfyUI mit Qwen Image rendert Bilder auf der Radeon 8060S.",
                "Der Strix Halo hat 128 GB unified memory, geteilt mit der GPU.",
                "Whisper transkribiert Audio auf derselben Maschine.",
                "Embedding-Modelle bilden Text auf dichte Vektoren für das Retrieval ab.",
            ]),
            ("quantisierungs-abwägungen", [
                "Quantisierung senkt den Speicherverbrauch großer Modelle.",
                "Niedrigere Präzision beschleunigt Decode bei geringem Qualitätsverlust.",
                "Der Strix Halo fasst große Modelle dank unified memory.",
                "Ein Reranker verfeinert das Dokument-Ranking nach dem Retrieval.",
            ]),
        ],
    },
}

EX = []
LANG = 'en'
# Piper-Stimme pro Sprache — /audio/speech akzeptiert ein voice-Feld; der
# Server globt das Voices-Verzeichnis pro Request (kein Restart nötig).
VOICE_BY_LANG = {"en": "en_US-lessac-high", "de": "de_DE-thorsten-high"}


def model_of(url):
    with urllib.request.urlopen(url + "/v1/models", timeout=15) as r:
        d = json.loads(r.read())
    m = (d.get("models") or d.get("data") or [])[0]
    return m.get("model") or m.get("name") or m.get("id")


def http_json(url, payload, timeout=180):
    req = urllib.request.Request(url, data=json.dumps(payload).encode(),
                                 headers={"Content-Type": "application/json"})
    t0 = time.monotonic()
    with urllib.request.urlopen(req, timeout=timeout) as r:
        data = json.loads(r.read())
    return data, round(time.monotonic() - t0, 3)


def chat(prompt, max_tokens=300, stream=False, image_b64=None):
    content = prompt
    if image_b64:
        content = [{"type": "text", "text": prompt},
                   {"type": "image_url", "image_url": {"url": "data:image/png;base64," + image_b64}}]
    payload = {"model": model_of(LLM),
               "messages": [{"role": "user", "content": content}],
               "max_tokens": max_tokens, "temperature": 0, "stream": stream}
    if stream:
        payload["stream_options"] = {"include_usage": True}
    req = urllib.request.Request(LLM + "/v1/chat/completions",
                                 data=json.dumps(payload).encode(),
                                 headers={"Content-Type": "application/json"})
    t0 = time.monotonic()
    if not stream:
        with urllib.request.urlopen(req, timeout=300) as resp:
            data = json.loads(resp.read())
        wall = round(time.monotonic() - t0, 3)
        msg = (data.get("choices") or [{}])[0].get("message") or {}
        text = msg.get("content") or ""
        reasoning = msg.get("reasoning_content") or ""
        ct = (data.get("usage") or {}).get("completion_tokens") or max(1, len(text) // 4)
        return {"text": text, "reasoning": reasoning, "wall_s": wall, "ttft_s": None,
                "completion_tokens": ct, "tok_s": round(ct / wall, 2) if wall > 0 else None}
    t_first, text, reasoning, usage = None, "", "", None
    with urllib.request.urlopen(req, timeout=300) as resp:
        for raw in resp:
            line = raw.decode("utf-8", "replace").strip()
            if not line.startswith("data:"):
                continue
            data = line[5:].strip()
            if data == "[DONE]":
                break
            try:
                ch = json.loads(data)
            except json.JSONDecodeError:
                continue
            if ch.get("usage"):
                usage = ch["usage"]
            for c in ch.get("choices") or []:
                d = c.get("delta") or {}
                piece, rsn = d.get("content") or "", d.get("reasoning_content") or ""
                if (piece or rsn) and t_first is None:
                    t_first = time.monotonic()
                text += piece
                reasoning += rsn
    wall = round(time.monotonic() - t0, 3)
    ttft = round(t_first - t0, 3) if t_first else None
    ct = (usage or {}).get("completion_tokens") or max(1, len(text) // 4)
    tok_s = round((ct - 1) / (wall - ttft), 2) if ct and ttft and wall - ttft > 0.02 else None
    return {"text": text, "reasoning": reasoning, "wall_s": wall, "ttft_s": ttft,
            "completion_tokens": ct, "tok_s": tok_s}


def add(ex_id, title, service, ok, wall, metrics, inp, outp, error=None):
    EX.append({"id": ex_id, "title": title, "service": service, "lang": LANG, "ok": ok,
               "wall_s": wall, "metrics": metrics, "input": inp, "output": outp,
               "error": error})
    print(f"{ex_id:14s} ok={ok} wall={wall}s", flush=True)


def wav_seconds(path):
    with wave.open(path, "rb") as w:
        return w.getnframes() / float(w.getframerate())


def tts_synth(text, dest, voice=""):
    payload = {"input": text, "model": "tts"}
    if voice:
        payload["voice"] = voice
    req = urllib.request.Request(TTS + "/audio/speech", data=json.dumps(payload).encode(),
                                 headers={"Content-Type": "application/json"})
    t0 = time.monotonic()
    with urllib.request.urlopen(req, timeout=180) as r:
        body = r.read()
    open(dest, "wb").write(body)
    return round(time.monotonic() - t0, 3)


def run_llm(d):
    for suffix, title, prompt, mx in d["chat"]:
        try:
            r = chat(prompt, mx)
            add(f"llm-{suffix}", title, "llm", True, r["wall_s"],
                {"tok_s": r["tok_s"], "completion_tokens": r["completion_tokens"],
                 "ttft_s": r["ttft_s"]},
                {"prompt": prompt}, {"response": r["text"]})
        except Exception as e:
            add(f"llm-{suffix}", title, "llm", False, 0, {}, {"prompt": prompt}, {}, str(e)[:200])
    try:
        r = chat(f"Hier ein Sachtext:\n\n{d['context_text']}\n\n{d['context_q']}", 150)
        add("llm-context", "Chat · langer Kontext + Frage", "llm", True, r["wall_s"],
            {"tok_s": r["tok_s"], "completion_tokens": r["completion_tokens"]},
            {"prompt": f"Sachtext ({len(d['context_text'])} Zeichen) + {d['context_q']}"},
            {"response": r["text"], "context_text": d["context_text"]})
    except Exception as e:
        add("llm-context", "Chat · langer Kontext + Frage", "llm", False, 0, {}, {}, {}, str(e)[:200])


def run_image(d, out):
    ok_ids = []
    for i, (suffix, prompt) in enumerate(d["image"], 1):
        dest = f"{out}/img-{i}.png"
        try:
            sys.path.insert(0, os.path.join(REPO, "tools", "bench", "image", "lib"))
            from comfy import ComfyClient, build_workflow
            c = ComfyClient(COMFY, timeout=120)
            t0 = time.monotonic()
            pid = c.queue(build_workflow(prompt, 1024, 1024, 20261222 + i, prefix="strix_examples"))
            entry = c.wait(pid, timeout=900)
            imgs = c.generated_images(entry)
            wall = round(time.monotonic() - t0, 2)
            if not imgs:
                raise RuntimeError("keine images im history-entry")
            c.fetch_image(imgs[0], dest)
            ok_ids.append(i)
            add(f"img-{i}", f"Bild · {prompt[:40]}…", "image", True, wall,
                {"size": "1024x1024", "steps": "8 (Turbo)"},
                {"prompt": prompt}, {"file": f"img-{i}.png", "note": "PNG 1024×1024"})
        except Exception as e:
            add(f"img-{i}", f"Bild · {prompt[:40]}…", "image", False, 0,
                {}, {"prompt": prompt}, {}, str(e)[:200])
    return ok_ids


def run_vision(d, ok_ids):
    for i, q in enumerate(d["vision"], 1):
        if i not in ok_ids:
            add(f"vis-{i}", f"Vision · {q[:40]}…", "vision", False, 0,
                {}, {}, {}, "Eingabebild fehlgeschlagen")
            continue
        try:
            b64 = base64.b64encode(open(f"{out_dir}/img-{i}.png", "rb").read()).decode()
            r = chat(q, 200, image_b64=b64)
            add(f"vis-{i}", f"Vision · {q[:40]}…", "vision", True, r["wall_s"],
                {"tok_s": r["tok_s"], "completion_tokens": r["completion_tokens"]},
                {"image": f"img-{i}.png", "prompt": q},
                {"response": r["text"]})
        except Exception as e:
            add(f"vis-{i}", f"Vision · {q[:40]}…", "vision", False, 0, {}, {}, {}, str(e)[:200])


def run_tts(d, out):
    for i, text in enumerate(d["tts"], 1):
        dest = f"{out}/tts-{i}.wav"
        try:
            wall = tts_synth(text, dest, VOICE_BY_LANG.get(LANG, ""))
            a_s = round(wav_seconds(dest), 2)
            add(f"tts-{i}", f"TTS · Beispiel {i}", "tts", True, wall,
                {"audio_s": a_s, "rtf": round(wall / a_s, 3) if a_s else None},
                {"text": text}, {"file": f"tts-{i}.wav", "note": f"WAV, {a_s} s Audio"})
        except Exception as e:
            add(f"tts-{i}", f"TTS · Beispiel {i}", "tts", False, 0, {}, {"text": text}, {}, str(e)[:200])


def run_stt(d, out):
    for i, sentence in enumerate(d["stt"], 1):
        dest = f"{out}/stt-{i}.wav"
        try:
            tts_synth(sentence, dest, VOICE_BY_LANG.get(LANG, ""))
            a_s = round(wav_seconds(dest), 2)
            t0 = time.monotonic()
            p = subprocess.run(["curl", "-sfS", "--max-time", "600", "-X", "POST",
                                STT + "/inference", "-F", f"file=@{dest}",
                                "-F", "response_format=json"], capture_output=True, timeout=610)
            wall = round(time.monotonic() - t0, 3)
            if p.returncode != 0:
                raise RuntimeError((p.stderr.decode()[:200] or "curl failed"))
            text = json.loads(p.stdout.decode("utf-8", "replace")).get("text", "")
            add(f"stt-{i}", f"STT · Beispiel {i} (Roundtrip)", "stt", True, wall,
                {"audio_s": a_s, "rtf": round(wall / a_s, 3) if a_s else None},
                {"file": f"stt-{i}.wav", "source_text": sentence,
                 "note": f"WAV per TTS erzeugt, {a_s} s Audio"},
                {"transcript": text})
        except Exception as e:
            add(f"stt-{i}", f"STT · Beispiel {i} (Roundtrip)", "stt", False, 0,
                {}, {"source_text": sentence}, {}, str(e)[:200])


def run_embed(d):
    for i, text in enumerate(d["embed"], 1):
        try:
            data, wall = http_json(EMBED + "/v1/embeddings", {"model": model_of(EMBED), "input": text})
            vec = data["data"][0]["embedding"]
            add(f"emb-{i}", f"Embed · Beispiel {i}", "embed", True, wall,
                {"dims": len(vec)}, {"text": text},
                {"dims": len(vec), "first_values": [round(v, 5) for v in vec[:8]]})
        except Exception as e:
            add(f"emb-{i}", f"Embed · Beispiel {i}", "embed", False, 0, {}, {"text": text}, {}, str(e)[:200])


def run_rerank(d):
    for i, (query, docs) in enumerate(d["rerank"], 1):
        try:
            data, wall = http_json(RERANK + "/v1/rerank",
                                   {"query": query, "documents": docs, "top_n": 3})
            res = data.get("results") or []
            add(f"rr-{i}", f"Rerank · „{query}“", "rerank", True, wall,
                {"docs": len(docs), "top_n": 3},
                {"query": query, "documents": docs},
                {"results": [{"rank": r_i + 1, "index": r.get("index"),
                              "score": round(r.get("relevance_score", 0), 4),
                              "doc": (r.get("document") or {}).get("text", "")[:90]}
                             for r_i, r in enumerate(res)]})
        except Exception as e:
            add(f"rr-{i}", f"Rerank · „{query}“", "rerank", False, 0, {}, {}, {}, str(e)[:200])


out_dir = None

def main():
    global out_dir, LANG, EX
    ap = argparse.ArgumentParser()
    ap.add_argument("--lang", default="en", choices=sorted(DATA))
    ap.add_argument("--out", default=None)
    ap.add_argument("--only", default=None, help="Komma-Liste: llm,image,vision,tts,stt,embed,rerank")
    a = ap.parse_args()
    LANG = a.lang
    out_dir = a.out or os.path.join(REPO, "output", "bench", f"examples-{a.lang}")
    os.makedirs(out_dir, exist_ok=True)
    d = DATA[a.lang]
    only = set(a.only.split(",")) if a.only else None
    def want(s):
        return only is None or s in only
    print(f"lang={a.lang} out={out_dir}", flush=True)
    ok_ids = []
    if want("image"):
        ok_ids = run_image(d, out_dir)
    if want("llm"):
        run_llm(d)
    if want("vision"):
        run_vision(d, ok_ids)
    if want("tts"):
        run_tts(d, out_dir)
    if want("stt"):
        run_stt(d, out_dir)
    if want("embed"):
        run_embed(d)
    if want("rerank"):
        run_rerank(d)
    # --only-Läufe mergen in das bestehende examples.json: Einträge anderer
    # Services bleiben erhalten, nur die neu gelaufenen werden ersetzt.
    prev_path = f"{out_dir}/examples.json"
    if only is not None and os.path.isfile(prev_path):
        try:
            with open(prev_path, encoding="utf-8") as f:
                old = json.load(f)
            new_ids = {e["id"] for e in EX}
            EX = [e for e in old
                  if e.get("service") not in only and e.get("id") not in new_ids] + EX
        except Exception as e:  # noqa: BLE001 — Merge ist Best-Effort
            print(f"WARN: Merge übersprungen ({e})", flush=True)
    # Atomic schreiben: ein Crash zwischen open("w") und dump() würde das
    # bestehende examples.json truncieren (passiert 22.12. — Set war danach leer).
    tmp_path = prev_path + ".tmp"
    with open(tmp_path, "w", encoding="utf-8") as f:
        json.dump(EX, f, ensure_ascii=False, indent=1)
    os.replace(tmp_path, prev_path)
    print(f"DONE {len(EX)} examples -> {out_dir}/examples.json", flush=True)


if __name__ == "__main__":
    main()