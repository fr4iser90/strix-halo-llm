#!/usr/bin/env python3
"""Image-Gen Bench Driver — ./bench image.

Misst s/Bild für ComfyUI (Qwen-Image-2.1-Turbo, :8189) und/oder die gufo
Image-Extension (POST /v1/images/generations). Stdlib-only, ein Prozess für
alle Läufe (vermeidet nix-shell-Overhead auf Jarvis zwischen Messungen).

Env (von run.sh gesetzt):
  IMAGE_ENGINE        comfyui | gufo-image
  IMAGE_BASE          ComfyUI-URL bzw. gufo-image-URL
  IMAGE_MODEL         gufo-image: served model id (default Qwen-Image-2.1-Turbo)
  IMAGE_SIZES         "1024x1024,1328x1328"
  IMAGE_RUNS          Läufe pro Größe (default 3)
  IMAGE_COLD          1 → erster Lauf nach Engine-Neustart (Modell-Load zählt)
  IMAGE_STEPS         gufo-image: steps (turbo: 8)
  IMAGE_PROMPTS       Zeilenweise Prompts (Rotation pro Lauf)
  IMAGE_OUT           Run-Verzeichnis (wird angelegt)
  IMAGE_TIMEOUT       Sekunden pro Bild (default 900)

Output: runs.jsonl · summary.json · images/ (PNGs)
"""
from __future__ import annotations

import base64
import json
import os
import statistics
import sys
import time
import urllib.error
import urllib.request

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from comfy import ComfyClient, ComfyError, build_workflow  # noqa: E402

DEFAULT_PROMPTS = [
    "A friendly red panda wearing a tiny astronaut helmet, sitting on a mushroom "
    "in a misty forest, soft cinematic lighting, highly detailed",
    "A ceramic teapot with crackled glaze on a wooden table, morning window light, "
    "shallow depth of field",
    "Isometric miniature of a cyberpunk noodle stall at night, neon signs, rain "
    "reflections, intricate detail",
    "A arctic fox standing on snow-covered rocks under northern lights, wide angle, "
    "photorealistic",
    "Vintage botanical illustration of a monstera leaf, cream background, fine ink "
    "lines, watercolor wash",
]


def env(name: str, default: str = "") -> str:
    return os.environ.get(name, default)


def mem_gtt() -> dict:
    """MemAvailable (GiB) + amdgpu-GTT-Nutzung (GiB); leer wenn nicht Linux/lesbar."""
    out: dict = {}
    try:
        with open("/proc/meminfo", encoding="utf-8") as f:
            for line in f:
                if line.startswith("MemAvailable:"):
                    out["mem_avail_gib"] = round(int(line.split()[1]) / (1024.0 * 1024.0), 2)
                    break
    except OSError:
        pass
    try:
        with open("/sys/class/drm/card0/device/mem_info_gtt_used", encoding="utf-8") as f:
            out["gtt_used_gib"] = round(int(f.read().strip()) / (1024.0 ** 3), 2)
    except (OSError, ValueError):
        pass
    return out


def parse_sizes(raw: str) -> list[tuple[int, int]]:
    sizes = []
    for part in raw.split(","):
        part = part.strip().lower()
        if not part:
            continue
        w, _, h = part.partition("x")
        sizes.append((int(w), int(h or w)))
    return sizes or [(1024, 1024)]


def http_json(url: str, payload: dict, timeout: float) -> dict:
    req = urllib.request.Request(
        url, data=json.dumps(payload).encode(), headers={"Content-Type": "application/json"}
    )
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.load(r)


def run_comfyui(cfg: dict, run_i: int, size: tuple[int, int], prompt: str, images_dir: str) -> dict:
    w, h = size
    out_path = os.path.join(images_dir, f"comfy_{run_i:03d}_{w}x{h}.png")
    c = ComfyClient(cfg["base"], timeout=60)
    t0 = time.monotonic()
    pid = c.queue(build_workflow(prompt, w, h, cfg["seed"] + run_i, prefix="strix_bench_image"))
    entry = c.wait(pid, timeout=cfg["timeout"])
    t1 = time.monotonic()
    imgs = c.generated_images(entry)
    saved_bytes = 0
    if imgs:
        c.fetch_image(imgs[0], out_path)
        saved_bytes = os.path.getsize(out_path)
    return {
        "run": run_i, "size": f"{w}x{h}", "ok": True,
        "wall_s": round(t1 - t0, 2), "image_bytes": saved_bytes,
        "prompt_id": pid, "prompt": prompt[:80],
    }


def run_gufo_image(cfg: dict, run_i: int, size: tuple[int, int], prompt: str) -> dict:
    w, h = size
    payload = {
        "model": cfg["model"], "prompt": prompt,
        "size": f"{w}x{h}", "seed": cfg["seed"] + run_i,
    }
    if cfg.get("steps"):
        payload["steps"] = cfg["steps"]
    t0 = time.monotonic()
    res = http_json(cfg["base"].rstrip("/") + "/v1/images/generations", payload, cfg["timeout"])
    t1 = time.monotonic()
    data = (res.get("data") or [{}])[0]
    b64 = data.get("b64_json") or ""
    saved = None
    saved_bytes = 0
    if b64:
        images_dir = cfg["images_dir"]
        os.makedirs(images_dir, exist_ok=True)
        saved = os.path.join(images_dir, f"gufoimg_{run_i:03d}_{w}x{h}.png")
        with open(saved, "wb") as f:
            f.write(base64.b64decode(b64))
        saved_bytes = os.path.getsize(saved)
    if not saved_bytes:
        return {"run": run_i, "size": f"{w}x{h}", "ok": False,
                "wall_s": round(t1 - t0, 2), "error": "keine b64_json in Antwort",
                "response": json.dumps(res)[:300]}
    return {
        "run": run_i, "size": f"{w}x{h}", "ok": True,
        "wall_s": round(t1 - t0, 2), "image_bytes": saved_bytes, "saved": saved,
        "prompt": prompt[:80],
    }


def main() -> int:
    engine = env("IMAGE_ENGINE", "comfyui")
    cfg = {
        "engine": engine,
        "base": env("IMAGE_BASE", "http://127.0.0.1:8189"),
        "model": env("IMAGE_MODEL", "Qwen-Image-2.1-Turbo"),
        "sizes": parse_sizes(env("IMAGE_SIZES", "1024x1024")),
        "runs": int(env("IMAGE_RUNS", "3")),
        "cold": env("IMAGE_COLD", "0") == "1",
        "steps": int(env("IMAGE_STEPS", "0") or 0),
        "prompts": [p for p in env("IMAGE_PROMPTS").splitlines() if p.strip()],
        "out": env("IMAGE_OUT"),
        "timeout": float(env("IMAGE_TIMEOUT", "900")),
        "seed": 20261222,
    }
    if not cfg["prompts"]:
        cfg["prompts"] = DEFAULT_PROMPTS
    if not cfg["out"]:
        print("error: IMAGE_OUT nicht gesetzt", file=sys.stderr)
        return 2
    images_dir = os.path.join(cfg["out"], "images")
    os.makedirs(images_dir, exist_ok=True)
    cfg["images_dir"] = images_dir

    if engine == "comfyui":
        c = ComfyClient(cfg["base"], timeout=30)
        try:
            missing = c.check_nodes()
            if missing:
                print(f"error: ComfyUI-Nodes fehlen (zu alt?): {missing}", file=sys.stderr)
                return 3
            miss_w = c.check_weights()
            if miss_w:
                print(f"error: Gewichte fehlen im Store: {miss_w} — "
                      "engines/comfyui/download-models.sh", file=sys.stderr)
                return 3
        except (urllib.error.URLError, OSError) as e:
            print(f"error: ComfyUI nicht erreichbar unter {cfg['base']}: {e}", file=sys.stderr)
            return 3
    elif engine == "gufo-image":
        try:
            urllib.request.urlopen(cfg["base"].rstrip("/") + "/v1/models", timeout=10).read()
        except (urllib.error.URLError, OSError) as e:
            print(f"error: gufo-image nicht erreichbar unter {cfg['base']}: {e}\n"
                  "  Start: gufo serve image --model qwen-image-2.1-turbo --port <PORT>\n"
                  "  Env:   GUFO_IMAGE_BASE_URL=http://127.0.0.1:<PORT>", file=sys.stderr)
            return 3
    else:
        print(f"error: unbekannte Engine {engine} (comfyui|gufo-image)", file=sys.stderr)
        return 2

    runs_path = os.path.join(cfg["out"], "runs.jsonl")
    run_i = 0
    results: list[dict] = []
    with open(runs_path, "w", encoding="utf-8") as fh:
        for size in cfg["sizes"]:
            for r in range(cfg["runs"]):
                run_i += 1
                prompt = cfg["prompts"][(run_i - 1) % len(cfg["prompts"])]
                cold = cfg["cold"] and r == 0 and size == cfg["sizes"][0]
                before = mem_gtt()
                t_start = time.time()
                t_run0 = time.monotonic()
                try:
                    if engine == "comfyui":
                        rec = run_comfyui(cfg, run_i, size, prompt, images_dir)
                    else:
                        rec = run_gufo_image(cfg, run_i, size, prompt)
                except (ComfyError, urllib.error.URLError, OSError, ValueError) as e:
                    rec = {"run": run_i, "size": f"{size[0]}x{size[1]}", "ok": False,
                           "wall_s": round(time.monotonic() - t_run0, 2),
                           "error": str(e)[:300], "prompt": prompt[:80]}
                rec.update({"engine": engine, "cold": cold, "t": round(t_start, 3),
                            "mem_avail_gib_before": before.get("mem_avail_gib"),
                            "gtt_used_gib_before": before.get("gtt_used_gib")})
                after = mem_gtt()
                rec["mem_avail_gib_after"] = after.get("mem_avail_gib")
                rec["gtt_used_gib_after"] = after.get("gtt_used_gib")
                results.append(rec)
                fh.write(json.dumps(rec, ensure_ascii=False) + "\n")
                fh.flush()
                status = "OK" if rec.get("ok") else "FAIL"
                print(f"  [{status}] run {run_i} {rec['size']} "
                      f"{rec.get('wall_s', '?')}s"
                      + (" (cold)" if cold else "")
                      + (f" — {rec.get('error', '')}" if not rec.get("ok") else ""),
                      flush=True)

    # Summary pro Größe
    by_size: dict = {}
    for size in cfg["sizes"]:
        key = f"{size[0]}x{size[1]}"
        rs = [r for r in results if r["size"] == key and r.get("ok")]
        walls = sorted(r["wall_s"] for r in rs)
        entry: dict = {"n_ok": len(rs), "n_total": sum(1 for r in results if r["size"] == key)}
        if walls:
            entry.update({
                "mean_s": round(statistics.mean(walls), 2),
                "median_s": round(statistics.median(walls), 2),
                "min_s": round(min(walls), 2),
                "max_s": round(max(walls), 2),
            })
            cold_rs = [r for r in rs if r.get("cold")]
            if cold_rs:
                entry["cold_s"] = cold_rs[0]["wall_s"]
        by_size[key] = entry

    mems = [r.get("mem_avail_gib_after") for r in results if r.get("mem_avail_gib_after")]
    gtts = [r.get("gtt_used_gib_after") for r in results if r.get("gtt_used_gib_after")]
    summary = {
        "engine": engine,
        "base": cfg["base"],
        "model": cfg["model"] if engine == "gufo-image" else "qwen_image_2.1_turbo_int8_convrot",
        "steps": cfg["steps"] or 8,
        "runs_total": len(results),
        "runs_ok": sum(1 for r in results if r.get("ok")),
        "by_size": by_size,
        "mem_avail_gib_min": round(min(mems), 2) if mems else None,
        "gtt_used_gib_max": round(max(gtts), 2) if gtts else None,
        "images_dir": images_dir,
        "prompts_used": len(cfg["prompts"]),
    }
    with open(os.path.join(cfg["out"], "summary.json"), "w", encoding="utf-8") as f:
        json.dump(summary, f, indent=2, ensure_ascii=False)
        f.write("\n")
    latest = os.path.join(os.path.dirname(cfg["out"].rstrip("/")), "latest")
    os.makedirs(latest, exist_ok=True)
    with open(os.path.join(latest, "image-summary.json"), "w", encoding="utf-8") as f:
        json.dump(summary, f, indent=2, ensure_ascii=False)
        f.write("\n")
    print(json.dumps(summary, indent=2, ensure_ascii=False))
    return 0 if summary["runs_ok"] == summary["runs_total"] else 1


if __name__ == "__main__":
    raise SystemExit(main())