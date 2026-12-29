#!/usr/bin/env python3
"""Control plane: HTTP start/stop/status for whitelisted services.

Läuft auf dem Inferenz-Host (systemd-Unit `stack-control`, see install/).
Ein Gateway leitet hierher weiter — dieser Daemon IST nicht das Gateway.

Gate = Capability-Entfernung: der Daemon kennt nur die Services in SERVICES
unten. Keine Kommando-Strings aus Requests, kein shell=True, unbekannte
IDs/Aktionen → 404. Der Token kommt aus CONTROL_TOKEN (Env-File, chmod 600);
ohne Token startet der Daemon nicht.
"""

from __future__ import annotations

import hmac
import json
import os
import subprocess
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent

# id → ("systemd", unit) | ("stack", engine, compose-Relativpfad)
# gufo-* setzt die native systemd-Installation voraus
# (engines/gufo/install/install.sh). Wer gufo per Container laufen lässt,
# trägt die gufo-IDs hier als ("stack", "gufo", "engines/gufo/compose.yaml").
SERVICES: dict[str, tuple[str, ...]] = {
    "gufo-llm": ("systemd", "gufo-llm"),
    "gufo-rerank": ("systemd", "gufo-rerank"),
    "gufo-asr": ("systemd", "gufo-asr"),
    "gufo-tts": ("systemd", "gufo-tts"),
    "gufo-image": ("systemd", "gufo-image"),
    "comfyui": ("stack", "comfyui", "engines/comfyui/compose.yaml"),
    "piper": ("stack", "piper", "engines/piper/compose.yaml"),
    "whisper": ("stack", "whisper", "engines/whisper-cpp/compose.yaml"),
    "llama": ("stack", "llama", "engines/llama-cpp/compose.yaml"),
}

SYSTEMD_ACTIONS = {"start": "start", "stop": "stop", "restart": "restart"}
STACK_ACTIONS = {"start": "up", "stop": "down", "restart": "restart"}

TOKEN = os.environ.get("CONTROL_TOKEN", "")
BIND = os.environ.get("CONTROL_BIND", "0.0.0.0")
PORT = int(os.environ.get("CONTROL_PORT", "9110"))


def _run(cmd: list[str], timeout: int) -> tuple[int, str]:
    try:
        r = subprocess.run(
            cmd, capture_output=True, text=True, timeout=timeout, cwd=ROOT
        )
        return r.returncode, (r.stdout or r.stderr).strip()
    except subprocess.TimeoutExpired:
        return 124, f"timeout nach {timeout}s: {' '.join(cmd)}"
    except OSError as e:  # Binary fehlt etc.
        return 127, str(e)


class Handler(BaseHTTPRequestHandler):
    server_version = "stack-control/0.1"

    def log_message(self, fmt: str, *args) -> None:
        # Nur Methode+Pfad loggen — niemals Header (TOKEN würde sonst ins Journal).
        print(f"{self.command} {self.path}", flush=True)

    def _send_json(self, status: int, payload: dict) -> None:
        body = json.dumps(payload).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _authorized(self) -> bool:
        got = self.headers.get("Authorization", "")
        return hmac.compare_digest(got, f"Bearer {TOKEN}")

    def do_GET(self) -> None:  # noqa: N802
        path = self.path.split("?", 1)[0]
        if not self._authorized():
            return self._send_json(401, {"error": "unauthorized"})
        if path == "/health":
            return self._send_json(
                200,
                {
                    "ok": True,
                    "stack_present": (ROOT / "stack").exists(),
                    "services": sorted(SERVICES),
                },
            )
        if path == "/services":
            out: dict[str, str] = {}
            for sid, spec in SERVICES.items():
                if spec[0] == "systemd":
                    rc, state = _run(["systemctl", "is-active", spec[1]], 15)
                    out[sid] = state if rc == 0 else (state or "unknown")
                else:
                    # --env-file wie ./stack: ohne .env scheitert die
                    # Interpolation (z. B. STT_MODELS) und der Status wäre
                    # fälschlich "unknown". Leeres Ergebnis = keine Container
                    # in DIESEM compose-Projekt ("none") — der Engine-Container
                    # kann aus einer anderen Installation stammen.
                    cmd = ["docker", "compose"]
                    if (ROOT / ".env").exists():
                        cmd += ["--env-file", str(ROOT / ".env")]
                    cmd += ["-f", spec[2], "ps", "--format", "{{.State}}"]
                    rc, state = _run(cmd, 30)
                    if rc != 0:
                        out[sid] = "unknown"
                    else:
                        out[sid] = " ".join(state.split()) or "none"
            return self._send_json(200, out)
        self._send_json(404, {"error": "not found"})

    def do_POST(self) -> None:  # noqa: N802
        if not self._authorized():
            return self._send_json(401, {"error": "unauthorized"})
        parts = self.path.split("?", 1)[0].strip("/").split("/")
        # Exactly: services/<id>/<action> — nothing else exists.
        if len(parts) != 3 or parts[0] != "services":
            return self._send_json(404, {"error": "not found"})
        _, sid, action = parts
        spec = SERVICES.get(sid)
        if spec is None:
            return self._send_json(404, {"error": f"unknown service: {sid}"})
        if spec[0] == "systemd":
            if action not in SYSTEMD_ACTIONS:
                return self._send_json(404, {"error": f"unknown action: {action}"})
            cmd = ["systemctl", SYSTEMD_ACTIONS[action], spec[1]]
            timeout = 120
        else:
            if action not in STACK_ACTIONS:
                return self._send_json(404, {"error": f"unknown action: {action}"})
            cmd = ["./stack", STACK_ACTIONS[action], spec[1]]
            timeout = 600  # compose up kann bei frischem Image bauen
        rc, msg = _run(cmd, timeout)
        # 202 = command dispatched; "fertig" ist erst, wenn /services + die
        # Service-eigene /ready bzw. der Container-State es melden (gufo-llm
        # braucht nach dem Start Minuten für das Laden der Gewichte).
        status = 202 if rc == 0 else 500
        return self._send_json(status, {"id": sid, "action": action, "rc": rc, "msg": msg})

    def do_PUT(self) -> None:  # noqa: N802
        self._send_json(405, {"error": "method not allowed"})

    def do_DELETE(self) -> None:  # noqa: N802
        self._send_json(405, {"error": "method not allowed"})


def main() -> None:
    if not TOKEN:
        raise SystemExit(
            "CONTROL_TOKEN fehlt — Daemon startet nicht. Token aus "
            "/etc/strix-halo-llm/control.env (install.sh rendert es)."
        )
    server = ThreadingHTTPServer((BIND, PORT), Handler)
    print(f"stack-control listening on {BIND}:{PORT} ROOT={ROOT}", flush=True)
    server.serve_forever()


if __name__ == "__main__":
    main()