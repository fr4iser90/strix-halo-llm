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

# Eingebaute Whitelist: id → ("systemd", unit[, user]) | ("stack", engine,
# compose-Relativpfad) | ("container", name) | ("compose", datei, project).
# gufo-* setzt die native systemd-Installation voraus
# (engines/gufo/install/install.sh). Wer gufo per Container laufen lässt,
# trägt die gufo-IDs hier als ("stack", "gufo", "engines/gufo/compose.yaml").
BUILTIN_SERVICES: dict[str, tuple[str, ...]] = {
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


# Optionale Host-Konfiguration: JSON-Objekt {id: {"type": …, …}}, das die
# eingebaute Whitelist ergänzt/überschreibt — Host-Details (Container-Namen
# usw.) bleiben so host-lokal und kommen nicht ins Repo. Pfad: $CONTROL_SERVICES
# oder <repo>/control/services.json (gitignoret). Fail-fast: ungültige
# Einträge stoppen den Daemon, damit eine kaputte Config nicht lautlos greift.
def _load_services() -> dict[str, tuple[str, ...]]:
    services = dict(BUILTIN_SERVICES)
    path = Path(
        os.environ.get("CONTROL_SERVICES", "") or ROOT / "control" / "services.json"
    )
    if not path.exists():
        return services
    try:
        override = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as e:
        raise SystemExit(f"services-Konfiguration {path} unlesbar: {e}")
    if not isinstance(override, dict):
        raise SystemExit(f"services-Konfiguration {path}: JSON-Objekt erwartet")
    for sid, spec in override.items():
        if not isinstance(spec, dict):
            raise SystemExit(f"services[{sid}]: Objekt mit 'type' erwartet")
        kind = spec.get("type")
        if kind == "systemd" and spec.get("unit"):
            services[sid] = ("systemd", spec["unit"], bool(spec.get("user", False)))
        elif kind == "stack" and spec.get("engine") and spec.get("compose"):
            services[sid] = ("stack", spec["engine"], spec["compose"])
        elif kind == "container" and spec.get("name"):
            services[sid] = ("container", spec["name"])
        elif kind == "compose" and spec.get("file"):
            # Fremde Compose-Projekte ausserhalb des Repo-Stacks: Actions und
            # Status kommen aus docker selbst. Eine systemd-oneshot-Wrapper-
            # Unit wuerde auch bei toten Containern "active" melden; die
            # Boot-Persistenz solcher Container liefert deren restart-Policy.
            services[sid] = ("compose", spec["file"], spec.get("project", ""))
        else:
            raise SystemExit(
                f"services[{sid}]: braucht 'type' + passendes Feld "
                "(unit | engine+compose | name | compose file)"
            )
    return services


SERVICES = _load_services()

ACTIONS = {"start": "start", "stop": "stop", "restart": "restart"}
STACK_ACTIONS = {"start": "up", "stop": "down", "restart": "restart"}

TOKEN = os.environ.get("CONTROL_TOKEN", "")
BIND = os.environ.get("CONTROL_BIND", "0.0.0.0")
PORT = int(os.environ.get("CONTROL_PORT", "9110"))


def _run(cmd: list[str], timeout: int, cwd: Path | None = None) -> tuple[int, str]:
    try:
        r = subprocess.run(
            cmd, capture_output=True, text=True, timeout=timeout, cwd=cwd or ROOT
        )
        return r.returncode, (r.stdout or r.stderr).strip()
    except subprocess.TimeoutExpired:
        return 124, f"timeout nach {timeout}s: {' '.join(cmd)}"
    except OSError as e:  # Binary fehlt etc.
        return 127, str(e)


def _systemctl(spec: tuple[str, ...]) -> list[str]:
    # NixOS-Hosts haben /etc/systemd/system als Store-Mount (read-only) —
    # eigene Units liegen dort als User-Units. 3-Tuple mit user-Flag (aus
    # services.json) → User-Scope; 2-Tuple der BUILTIN_SERVICES bleibt
    # System-Scope (native gufo-Installation via install.sh).
    return ["systemctl", "--user"] if len(spec) > 2 and spec[2] else ["systemctl"]


def _compose(spec: tuple[str, ...]) -> list[str]:
    cmd = ["docker", "compose"]
    if len(spec) > 2 and spec[2]:
        cmd += ["-p", spec[2]]
    return cmd + ["-f", spec[1]]


def _compose_cwd(spec: tuple[str, ...]) -> Path:
    # .env und relative Pfade loest compose gegen das Compose-Verzeichnis auf.
    return Path(spec[1]).parent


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
                    rc, state = _run(_systemctl(spec) + ["is-active", spec[1]], 15)
                    out[sid] = state if rc == 0 else (state or "unknown")
                elif spec[0] == "container":
                    rc, state = _run(
                        ["docker", "inspect", "-f", "{{.State.Status}}", spec[1]], 15
                    )
                    out[sid] = state if rc == 0 else "unknown"
                elif spec[0] == "compose":
                    rc, state = _run(
                        _compose(spec) + ["ps", "--format", "{{.State}}"],
                        30,
                        cwd=_compose_cwd(spec),
                    )
                    out[sid] = (
                        "unknown" if rc != 0 else (" ".join(state.split()) or "none")
                    )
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
        cwd: Path | None = None
        if spec[0] == "systemd":
            if action not in ACTIONS:
                return self._send_json(404, {"error": f"unknown action: {action}"})
            cmd = _systemctl(spec) + [ACTIONS[action], spec[1]]
            timeout = 120
        elif spec[0] == "container":
            if action not in ACTIONS:
                return self._send_json(404, {"error": f"unknown action: {action}"})
            cmd = ["docker", ACTIONS[action], spec[1]]
            timeout = 120
        elif spec[0] == "compose":
            actions = {"start": ["up", "-d"], "stop": ["down"], "restart": ["restart"]}
            if action not in actions:
                return self._send_json(404, {"error": f"unknown action: {action}"})
            cmd = _compose(spec) + actions[action]
            timeout = 120
            cwd = _compose_cwd(spec)
        else:
            if action not in STACK_ACTIONS:
                return self._send_json(404, {"error": f"unknown action: {action}"})
            cmd = ["./stack", STACK_ACTIONS[action], spec[1]]
            timeout = 600  # compose up kann bei frischem Image bauen
        rc, msg = _run(cmd, timeout, cwd)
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
            "CONTROL_TOKEN fehlt — Daemon startet nicht. Token kommt aus dem "
            "EnvironmentFile der Unit (s. control/README.md)."
        )
    server = ThreadingHTTPServer((BIND, PORT), Handler)
    print(f"stack-control listening on {BIND}:{PORT} ROOT={ROOT}", flush=True)
    server.serve_forever()


if __name__ == "__main__":
    main()