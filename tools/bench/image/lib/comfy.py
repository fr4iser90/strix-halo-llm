#!/usr/bin/env python3
"""ComfyUI API client + Qwen-Image-2.1-Turbo workflow builder.

Stdlib-only (läuft auf Jarvis via bench_python / nix-shell -p python3).
Genutzt von tools/bench/image/run.sh und tools/bench/mix/mix_run.py.

Workflow-Rezept (offielles Comfy-Org-Turbo-Template, gemessen auf Jarvis):
UNETLoader + CLIPLoader(type qwen_image) + VAELoader → TextEncodeQwenImage21
(resolution; positive+negative über Slot 0/1) → QwenImage21Cache → CFGGuider(cfg 1)
+ ManualSigmas(8 Turbo-Sigmas) + euler + SamplerCustomAdvanced → VAEDecode → SaveImage.

Einmal-Aufruf (Smoke):
  python3 comfy.py --base http://127.0.0.1:8189 --out /tmp/x.png "a red panda"
"""
from __future__ import annotations

import argparse
import json
import time
import urllib.error
import urllib.request
from typing import Any

# 8-Schritt-Turbo-Sigmas (ManualSigmas) — fest, wie im Comfy-Org-Template.
TURBO_SIGMAS = "1.0, 0.978453, 0.95418, 0.926626, 0.89508, 0.845148, 0.704534, 0.414568, 0"

# Gewichte, die im ComfyUI-Store liegen müssen (download-models.sh).
MODEL_FILES = {
    "unet": "qwen_image_2.1_turbo_int8_convrot.safetensors",
    "clip": "qwen3vl_8b_int8_convrot.safetensors",
    "vae": "qwen_image_2.1_vae_bf16.safetensors",
}

REQUIRED_NODES = (
    "UNETLoader", "CLIPLoader", "VAELoader", "TextEncodeQwenImage21",
    "QwenImage21Cache", "ManualSigmas", "CFGGuider", "SamplerCustomAdvanced",
)


class ComfyError(RuntimeError):
    pass


class ComfyClient:
    """Minimaler ComfyUI-API-Client (HTTP, stdlib)."""

    def __init__(self, base: str = "http://127.0.0.1:8189", timeout: float = 60.0):
        self.base = base.rstrip("/")
        self.timeout = timeout
        self.client_id = f"strix-bench-{int(time.time())}"

    def get(self, path: str) -> Any:
        with urllib.request.urlopen(self.base + path, timeout=self.timeout) as r:
            return json.load(r)

    def post(self, path: str, payload: dict, timeout: float | None = None) -> Any:
        req = urllib.request.Request(
            self.base + path,
            data=json.dumps(payload).encode(),
            headers={"Content-Type": "application/json"},
        )
        with urllib.request.urlopen(req, timeout=timeout or self.timeout) as r:
            return json.load(r)

    def system_stats(self) -> dict:
        return self.get("/system_stats")

    def check_nodes(self) -> list[str]:
        """Liste fehlender Node-Typen (leer = alles da)."""
        oi = self.get("/object_info")
        return [t for t in REQUIRED_NODES if t not in oi]

    def check_weights(self) -> list[str]:
        """Liste fehlender Gewichte im Store (leer = alles da)."""
        oi = self.get("/object_info")
        pools = {
            "unet": oi["UNETLoader"]["input"]["required"]["unet_name"][0],
            "clip": oi["CLIPLoader"]["input"]["required"]["clip_name"][0],
            "vae": oi["VAELoader"]["input"]["required"]["vae_name"][0],
        }
        return [f"{k}/{v}" for k, v in MODEL_FILES.items() if v not in pools.get(k, [])]

    def queue(self, workflow: dict) -> str:
        res = self.post("/prompt", {"prompt": workflow, "client_id": self.client_id})
        pid = res.get("prompt_id")
        if not pid:
            raise ComfyError(f"/prompt Antwort ohne prompt_id: {json.dumps(res)[:300]}")
        if res.get("node_errors"):
            raise ComfyError(f"node_errors: {json.dumps(res['node_errors'])[:300]}")
        return pid

    def wait(self, prompt_id: str, timeout: float = 900.0, poll: float = 2.0) -> dict:
        """Wartet auf /history/{id}; liefert den Entry (status completed)."""
        deadline = time.monotonic() + timeout
        last_err: Exception | None = None
        while time.monotonic() < deadline:
            try:
                hist = self.get(f"/history/{prompt_id}")
            except Exception as e:  # noqa: BLE001 — Server noch nicht bereit
                last_err = e
                time.sleep(poll)
                continue
            entry = (hist or {}).get(prompt_id)
            if not entry:
                time.sleep(poll)
                continue
            status = entry.get("status", {})
            if status.get("completed") or status.get("status_str") == "success":
                return entry
            if status.get("status_str") == "error":
                msgs = []
                for m in entry.get("messages", []):
                    if isinstance(m, list) and m and m[0] == "execution_error":
                        msgs.append(json.dumps(m[1])[:500])
                raise ComfyError(f"execution_error: {'; '.join(msgs) or 'unbekannt'}")
            time.sleep(poll)
        raise ComfyError(f"timeout nach {timeout}s (prompt_id={prompt_id}) last_err={last_err}")

    def fetch_image(self, img: dict, dest: str) -> str:
        url = (
            f"{self.base}/view?filename={img['filename']}"
            f"&subfolder={img.get('subfolder', '')}&type=output"
        )
        with urllib.request.urlopen(url, timeout=self.timeout) as r:
            data = r.read()
        with open(dest, "wb") as f:
            f.write(data)
        return dest

    def generated_images(self, entry: dict) -> list[dict]:
        outs: list[dict] = []
        for node_out in (entry.get("outputs") or {}).values():
            for img in node_out.get("images", []) or []:
                outs.append(img)
        return outs


def build_workflow(
    prompt_text: str,
    width: int = 1024,
    height: int = 1024,
    seed: int = 20261222,
    sigmas: str = TURBO_SIGMAS,
    prefix: str = "strix_bench",
) -> dict:
    """API-Prompt aus dem offiziellen Comfy-Org-Turbo-Template ableiten."""
    # TextEncodeQwenImage21 erwartet `resolution` (Seitenlänge der Text-Codierung);
    # beim Template = Latent-Seite. Für Nicht-Quadrat das Maximum nehmen.
    resolution = max(int(width), int(height))
    return {
        "unet": {"class_type": "UNETLoader", "inputs": {
            "unet_name": MODEL_FILES["unet"], "weight_dtype": "default"}},
        "clip": {"class_type": "CLIPLoader", "inputs": {
            "clip_name": MODEL_FILES["clip"], "type": "qwen_image", "device": "default"}},
        "vae": {"class_type": "VAELoader", "inputs": {"vae_name": MODEL_FILES["vae"]}},
        "pos": {"class_type": "TextEncodeQwenImage21", "inputs": {
            "clip": ["clip", 0], "prompt": prompt_text,
            "negative_prompt": "", "resolution": resolution}},
        "cache": {"class_type": "QwenImage21Cache", "inputs": {
            "model": ["unet", 0], "device": "auto", "dtype": "default"}},
        "latent": {"class_type": "EmptyLatentImage", "inputs": {
            "width": int(width), "height": int(height), "batch_size": 1}},
        "sigmas": {"class_type": "ManualSigmas", "inputs": {"sigmas": sigmas}},
        "sampler": {"class_type": "KSamplerSelect", "inputs": {"sampler_name": "euler"}},
        "noise": {"class_type": "RandomNoise", "inputs": {"noise_seed": int(seed)}},
        "guider": {"class_type": "CFGGuider", "inputs": {
            "model": ["cache", 0], "positive": ["pos", 0], "negative": ["pos", 1], "cfg": 1.0}},
        "sca": {"class_type": "SamplerCustomAdvanced", "inputs": {
            "noise": ["noise", 0], "guider": ["guider", 0], "sampler": ["sampler", 0],
            "sigmas": ["sigmas", 0], "latent_image": ["latent", 0]}},
        "decode": {"class_type": "VAEDecode", "inputs": {"samples": ["sca", 0], "vae": ["vae", 0]}},
        "save": {"class_type": "SaveImage", "inputs": {
            "filename_prefix": prefix, "images": ["decode", 0]}},
    }


def generate(
    base: str,
    prompt_text: str,
    out_path: str,
    width: int = 1024,
    height: int = 1024,
    seed: int = 20261222,
    timeout: float = 900.0,
) -> dict:
    """Ein Bild: workflow bauen → posten → warten → laden. Liefert Metriken."""
    c = ComfyClient(base)
    t0 = time.monotonic()
    pid = c.queue(build_workflow(prompt_text, width, height, seed))
    entry = c.wait(pid, timeout=timeout)
    t1 = time.monotonic()
    imgs = c.generated_images(entry)
    saved = None
    if imgs:
        import os
        os.makedirs(os.path.dirname(out_path) or ".", exist_ok=True)
        c.fetch_image(imgs[0], out_path)
        saved = out_path
    return {
        "wall_s": round(t1 - t0, 2),
        "prompt_id": pid,
        "images": imgs,
        "saved": saved,
        "width": width,
        "height": height,
        "seed": seed,
    }


def main() -> int:
    ap = argparse.ArgumentParser(description="ComfyUI Qwen-Image-2.1-Turbo Einmal-Test")
    ap.add_argument("--base", default="http://127.0.0.1:8189")
    ap.add_argument("--out", default="/tmp/comfy_bench.png")
    ap.add_argument("--size", default="1024x1024")
    ap.add_argument("--seed", type=int, default=20261222)
    ap.add_argument("--timeout", type=float, default=900.0)
    ap.add_argument("prompt", nargs="?", default=(
        "A friendly red panda wearing a tiny astronaut helmet, sitting on a mushroom "
        "in a misty forest, soft cinematic lighting, highly detailed"))
    a = ap.parse_args()
    w, h = (int(x) for x in a.size.lower().split("x"))
    try:
        res = generate(a.base, a.prompt, a.out, w, h, a.seed, a.timeout)
    except (ComfyError, urllib.error.URLError, OSError) as e:
        print(f"FEHLER: {e}")
        return 1
    print(json.dumps({k: v for k, v in res.items() if k != "images"}, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())