# Control plane — HTTP-Start/Stopp für den Repo-Stack

Kleiner Daemon auf dem Inferenz-Host, der genau zwei bestehende Steuerungs-
mechanismen über HTTP einsammelt: die **systemd-Units** der nativen gufo-
Installation (`engines/gufo/install/`) und **`./stack up|down|restart`** für die
Compose-Engines. Ein On-Prem-Gateway leitet seine Service-Endpoints hierher
weiter — dieser Daemon ist nicht das Gateway und kennt keine Host-Namen.

```
Gateway-Endpoint ──HTTP + Bearer──▶ stack-control (:9110) ──▶ systemctl <unit>
                                                           └─▶ ./stack <up|down|restart> <engine>
```

## Endpoints

| Route | Wirkung |
|---|---|
| `GET /health` | 200 + Self-Check: Whitelist, `./stack` vorhanden? |
| `GET /services` | Status je Service (`systemctl is-active` bzw. `docker compose ps --env-file .env`). `none` = keine Container in diesem compose-Projekt (Engine-Container ggf. aus einer anderen Installation gestartet — dann targett `down` sie nicht). `unknown` = compose-Fehler. |
| `POST /services/{id}/start\|stop\|restart` | **202** = Kommando dispatcht. „Fertig" ist erst, wenn `/services` (und bei gufo-llm zusätzlich `:8080/ready`) es meldet — das Laden der Gewichte dauert Minuten. |

Alles andere → 404; falscher/fehlender Token → 401; PUT/DELETE → 405.

## Whitelist (das Gate)

Der Daemon akzeptiert **keine Kommando-Strings** aus Requests — nur diese IDs
(kodiert in `server.py` → `BUILTIN_SERVICES`, erweiterbar via
[services.json](#host-overrides-controlservicesjson-optional)). Was nicht in
der Map steht, existiert HTTP-seitig nicht:

| id | Art | Ziel | Annahme |
|---|---|---|---|
| `gufo-llm` `gufo-rerank` `gufo-asr` `gufo-tts` `gufo-image` | systemd | `gufo-*.service` | native Installation via `engines/gufo/install/install.sh` |
| `comfyui` | stack | `./stack up\|down\|restart comfyui` | Compose-Engine |
| `piper` | stack | dito | Compose-Engine |
| `whisper` | stack | dito | Compose-Engine |
| `llama` | stack | dito | Compose-Engine (RAG) |

Wer gufo per Container laufen lässt, trägt die gufo-IDs in `SERVICES` auf
`("stack", "gufo", "engines/gufo/compose.yaml")` um.

## Host-Overrides (`control/services.json`, optional)

Host-spezifische Namen gehören **nicht** ins Repo. Eine optionale JSON-Datei —
Pfad via `$CONTROL_SERVICES`, Default `<repo>/control/services.json` (gitignoret) —
ergänzt oder überschreibt die eingebaute Whitelist:

```json
{
  "comfyui": { "type": "container", "name": "comfyui-21" },
  "gufo-medgemma": { "type": "systemd", "unit": "gufo-medgemma", "user": true },
  "llama": { "type": "compose", "file": "/home/<user>/.config/llm-stack/rag.yaml" }
}
```

| type | Felder | Actions | Status-Quelle |
|---|---|---|---|
| `systemd` | `unit`, optional `user: true` | `systemctl [--user] start/stop/restart` | `systemctl [--user] is-active` |
| `stack` | `engine`, `compose` | `./stack up/down/restart` | `docker compose ps --env-file .env` |
| `container` | `name` | `docker start/stop/restart` | `docker inspect .State.Status` |
| `compose` | `file` (absolut), optional `project` | `docker compose up -d / down / restart` | `docker compose ps --format {{.State}}` |

`compose` adressiert **fremde Compose-Projekte** ausserhalb des Repo-Stacks
(z. B. ein RAG-Stack unter `~/.config/`): Actions und Status kommen aus docker
selbst, `.env`/relative Pfade loesen gegen das Compose-Verzeichnis auf. Bewusst
keine systemd-oneshot-Wrapper-Units: die wuerden auch bei toten Containern
`active` melden; die Boot-Persistenz solcher Container liefert deren
`restart`-Policy (`unless-stopped`).

`user: true` adressiert **User-Units** (`systemctl --user`) statt System-Units —
auf NixOS-Hosts der einzige schreibbare Weg für eigene Units (`/etc/systemd/system`
ist ein read-only Store-Mount; eigene Units liegen unter
`~/.config/systemd/user/`). Ohne das Feld greift System-Scope wie bei den
eingebauten gufo-IDs.

Ungültige Einträge → der Daemon verweigert den Start (fail-fast, wie ohne Token).

## Installation (auf dem Inferenz-Host)

```bash
control/install/install.sh                # rendert Env + Unit, enables, startet :9110
control/install/install.sh --no-start     # nur installieren
control/install/install.sh --force-env    # Env überschreiben → NEUES Token
sudo control/install/install.sh --uninstall
```

Config **eine** Stelle: `/etc/strix-halo-llm/control.env` (chmod 600, root):
`CONTROL_TOKEN`, `CONTROL_PORT`, `CONTROL_BIND`. Das Token generiert das
Install-Skript selbst (`openssl rand -hex 32`) und gibt es **nie** auf der
Konsole aus — lesen mit `sudo sed -n 's/^CONTROL_TOKEN=//p' …`. Ohne Token
verweigert `server.py` den Start.

Der Daemon läuft als **root** (systemctl + docker-Socket). Die HTTP-Fläche
exponiert trotzdem nur die Whitelist. Tightere Variante, wenn root vermieden
werden soll: Daemon als unprivilegierter User + ein `sudoers`-Eintrag pro
Unit (`<user> ALL=(root) NOPASSWD: /bin/systemctl start gufo-llm, …`) — dann
ist selbst der Daemon-Code nicht mehr voll rootfähig.

## Gateway-Anbindung (Muster — keine echten Host-Daten im Repo)

```
Gateway:  POST /control/<id>/<action>
   ──▶  http://<INFERENZ_HOST>:9110/services/<id>/<action>
        Header: Authorization: Bearer <CONTROL_TOKEN>
```

Response 1:1 durchreichen (202/401/404/500 + JSON-Body). Der Gateway-Body
braucht **keinen** eigenen Service-Namen-Mapping — die Whitelist sitzt
einzig in `server.py`.

## Self-Verification (nach der Installation)

```bash
TOKEN=$(sudo sed -n 's/^CONTROL_TOKEN=//p' /etc/strix-halo-llm/control.env)
curl -fsS http://127.0.0.1:9110/health -H "Authorization: Bearer $TOKEN"   # 200
curl -fsS http://127.0.0.1:9110/services -H "Authorization: Bearer $TOKEN" # Status-Tabelle
# Negativ-Tests — das Gate ist erst bewiesen, wenn diese rot sein müssen:
curl -s -o /dev/null -w '%{http_code}\n' http://127.0.0.1:9110/services    # → 401
curl -s -o /dev/null -w '%{http_code}\n' -X POST \
  http://127.0.0.1:9110/services/nope/start -H "Authorization: Bearer $TOKEN"  # → 404
curl -s -o /dev/null -w '%{http_code}\n' -X POST \
  http://127.0.0.1:9110/services/gufo-llm/reboot -H "Authorization: Bearer $TOKEN" # → 404
```

Ersten Action-Test lieber auf einem Compose-Service fahren (`piper`),
nicht auf `gufo-llm` — dort kostet jeder Test einen Minuten-Reload.

## Grenzen

- Auth besteht nur aus dem Bearer-Token: nur LAN binden (`CONTROL_BIND`)
  oder per Firewall auf den Gateway-Host beschränken. Nicht exponieren.
- `./stack up` kann bei frischem Image **bauen** (Minuten) — deshalb Timeout
  600 s für stack-Actions und 202-Semantik.
- Requests werden nicht geloggt (nur Methode+Pfad) — der Token steht im
  Header und darf nicht ins Journal.
- Was dieser Daemon NICHT kann: Konfiguration ändern, Modelle laden/entladen,
  Ports verschieben. Dafür gibt es weiterhin `./stack`, `gufo.env` und
  `engines/gufo/install/`.