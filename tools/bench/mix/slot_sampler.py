#!/usr/bin/env python3
"""slot_sampler.py — 1-Hz-Monitor für gufo-Slot-Belegung neben Bench-Läufen.

Läuft PARALLEL zu `./bench mix` (BYO — startet/stoppt nichts) und schreibt
pro Sekunde eine CSV-Zeile:

  ts_iso · slots_total · slots_busy (is_processing=true) · n_ctx ·
  prompt_tokens_live (Summe über Slots) · tok_prompt_total /
  tok_pred_total (gufo /metrics, kumulativ) · watts (Sidecar /power)

Damit ist pro Lauf ableitbar: wie viele der 4×262k-Sessions gleichzeitig
belegt waren, wann, und wie sich Token-Durchsatz + Watt über die Zeit
entwickeln.

Usage:
  python3 slot_sampler.py <out.csv> [interval_s] [duration_s]

URLs per Env (Defaults = lokaler Stack):
  GUFO_SLOTS_URL=http://127.0.0.1:8080/slots
  GUFO_METRICS_URL=http://127.0.0.1:8080/metrics
  SIDECAR_POWER_URL=http://127.0.0.1:9105/power

Zuordnung zum Run: CSV-Timestamp = Startzeit; parallel gestartete mix-Läufe
legen output/bench/mix/<stamp>/ an — gemeinsames Zeitfenster gehört zusammen.
"""

from __future__ import annotations

import csv
import json
import os
import sys
import time
import urllib.request
from datetime import datetime, timezone

SLOTS_URL = os.environ.get("GUFO_SLOTS_URL", "http://127.0.0.1:8080/slots")
METRICS_URL = os.environ.get("GUFO_METRICS_URL", "http://127.0.0.1:8080/metrics")
POWER_URL = os.environ.get("SIDECAR_POWER_URL", "http://127.0.0.1:9105/power")

FIELDS = [
    "ts_iso", "slots_total", "slots_busy", "n_ctx", "prompt_tokens_live",
    "tok_prompt_total", "tok_pred_total", "watts",
]


def _get(url: str, timeout: float = 2.0) -> str:
    try:
        with urllib.request.urlopen(url, timeout=timeout) as r:
            return r.read().decode("utf-8", "replace")
    except Exception:
        return ""


def _counter(metrics_text: str, name: str):
    for line in metrics_text.splitlines():
        if line.startswith(name + " "):
            try:
                return int(float(line.split()[1]))
            except (IndexError, ValueError):
                return None
    return None


def _slots(text: str):
    try:
        data = json.loads(text)
    except ValueError:
        return None
    return data if isinstance(data, list) else None


def _watts(text: str):
    if not text:
        return ""
    try:
        return json.loads(text).get("watts", "")
    except ValueError:
        return ""


def main(argv: list[str]) -> int:
    if len(argv) < 2:
        print(__doc__, file=sys.stderr)
        return 2
    out_path = argv[1]
    interval = float(argv[2]) if len(argv) > 2 else 1.0
    duration = float(argv[3]) if len(argv) > 3 else 3600.0

    end = time.monotonic() + duration
    with open(out_path, "w", newline="", encoding="utf-8") as fh:
        w = csv.writer(fh)
        w.writerow(FIELDS)
        while time.monotonic() < end:
            slots_text = _get(SLOTS_URL)
            slots = _slots(slots_text)
            metrics_text = _get(METRICS_URL)
            row = {
                "ts_iso": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.%f")[:-3] + "Z",
                "slots_total": len(slots) if slots is not None else "",
                "slots_busy": (
                    sum(1 for s in slots if s.get("is_processing"))
                    if slots is not None else ""
                ),
                "n_ctx": (slots[0].get("n_ctx") if slots else "") or "",
                "prompt_tokens_live": (
                    sum(int(s.get("n_prompt_tokens") or 0) for s in slots)
                    if slots is not None else ""
                ),
                "tok_prompt_total": (
                    _counter(metrics_text, "llamacpp:prompt_tokens_total")
                    if metrics_text else ""
                ),
                "tok_pred_total": (
                    _counter(metrics_text, "llamacpp:tokens_predicted_total")
                    if metrics_text else ""
                ),
                "watts": _watts(_get(POWER_URL)),
            }
            w.writerow([row[f] for f in FIELDS])
            fh.flush()
            time.sleep(interval)
    print(f"slot-sampler → {out_path}", flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))