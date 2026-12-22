#!/usr/bin/env python3
"""Merged Zwei-Lauf-Paar (seq + full) → EIN latest/mix-summary.json.

Hintergrund: `./bench mix --phases full` allein hat keine Baselines → keine
Degradation. Die Page (stack_pages.py) will aber EIN gemergtes Dokument mit
seq-Phasen (llm/audio/llm-image) + full-Phase + Degradation gegen seq-Baselines.
Das manuelle Merge vom 2026-12-22 (163042Z + 163518Z) wird hier kodiert — plus
zwei Fixes:

  * baselines werden ERHALTEN (nicht genullt) → merged File self-kontistent.
  * Provenance: runs[] mit Stamp/Verdict/Jobs beider Läufe.

Semantik (identisch zum manuellen Merge):
  phases          = seq-Phasen (ohne 'full') + full-Phase
  degradation_pct = neu berechnet gegen seq-Baselines (mix_run.degradation)
  resources       = aggregiert (samples sum, min/max gemerged, Means gewichtet)
  verdict         = Verdict des FULL-Laufs (Vollast ist der Headline-Badge);
                    seq-Verdict liegt in runs[] / seq_verdict.

Usage:
  merge_mix.py SEQ/summary.json FULL/summary.json [--out PATH]

Default --out: <mix-root>/latest/mix-summary.json (Eltern-Eltern des seq-Files).
"""
from __future__ import annotations

import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from mix_run import CONFIG, degradation  # noqa: E402  (stdlib-only, keine Side-Effects)


def load(path: str) -> dict:
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def phase_of(plist: list[dict], name: str) -> dict | None:
    for p in plist:
        if p.get("phase") == name:
            return p
    return None


def agg_resources(rs: list[dict]) -> dict:
    rs = [r for r in rs if r]
    if not rs:
        return {}
    out: dict = {}

    def wmean(key: str):
        num = den = 0.0
        for r in rs:
            v, s = r.get(key), r.get("samples", 0)
            if v is not None and s:
                num += v * s
                den += s
        return round(num / den, 2) if den else None

    for key, fn in (
        ("mem_avail_min_gib", min),
        ("gtt_used_max_gib", max),
        ("power_max_w", max),
        ("temp_max_c", max),
    ):
        vals = [r[key] for r in rs if r.get(key) is not None]
        out[key] = fn(vals) if vals else None
    for key in ("mem_avail_mean_gib", "power_mean_w"):
        out[key] = wmean(key)
    out["samples"] = sum(r.get("samples", 0) for r in rs)
    return out


def main() -> int:
    if len(sys.argv) < 3:
        print(__doc__, file=sys.stderr)
        return 2
    seq_path, full_path = sys.argv[1], sys.argv[2]
    out = None
    if "--out" in sys.argv:
        out = sys.argv[sys.argv.index("--out") + 1]

    seq, full = load(seq_path), load(full_path)
    seq_ph = [p for p in seq.get("phases", []) if p.get("phase") != "full"]
    full_ph = list(full.get("phases", []))
    if not phase_of(full_ph, "full"):
        print("error: zweites File enthält keine 'full'-Phase", file=sys.stderr)
        return 2
    if not seq_ph:
        print("error: erstes File enthält keine seq-Phasen (llm/audio/llm-image)", file=sys.stderr)
        return 2

    # Baselines aus dem seq-Lauf (gleiche Formel wie mix_run.main).
    base_llm = (phase_of(seq_ph, "llm") or {}).get("per_service", {}).get("llm", {})
    base_audio = (phase_of(seq_ph, "audio") or {}).get("per_service", {})
    baselines = {
        "llm_ttft_mean_s": base_llm.get("ttft_mean_s"),
        "llm_tok_s_mean": base_llm.get("tok_s_mean"),
        "stt_rtf_mean": (base_audio.get("stt") or {}).get("rtf_mean"),
        "tts_wall_mean_s": (base_audio.get("tts") or {}).get("wall_mean_s"),
    }

    phases = seq_ph + full_ph
    degrade: dict = {}
    for p in phases:
        if p.get("phase") in ("llm", "audio"):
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
            d["stt_rtf_degrade_pct"] = degradation(baselines["stt_rtf_mean"],
                                                   ps["stt"].get("rtf_mean"))
        if "tts" in ps:
            d["tts_wall_degrade_pct"] = degradation(baselines["tts_wall_mean_s"],
                                                    ps["tts"].get("wall_mean_s"))
        degrade[p["phase"]] = d

    merged = dict(full)
    merged["stamp"] = f"{seq.get('stamp', '?')} (seq) + {full.get('stamp', '?')} (full)"
    merged["phases"] = phases
    merged["baselines"] = baselines
    merged["degradation_pct"] = degrade
    merged["resources"] = agg_resources([seq.get("resources", {}), full.get("resources", {})])
    merged["seq_verdict"] = seq.get("verdict")

    # Verdicts neu bewertet unter aktueller Policy (mix_run.CONFIG: Floor 5 seit
    # 22.12., User-Entscheidung). Stamp-Summaries behalten ihr Runzeit-Verdict;
    # merged File + runs[].verdict_recomputed sind die Page-Quelle. Gleicht die
    # Regeln aus mix_run.main() 1:1 ab.
    min_mem = CONFIG.get("min_mem_gib", 5.0)
    warn_limit = CONFIG.get("warn_degrade_pct", 30.0)

    def adjudicate(ph_list: list[dict], res: dict, deg_keys: list[str]) -> tuple[list, list]:
        probs: list[str] = []
        wrn: list[str] = []
        for p in ph_list:
            if p["jobs"] and p["fail"] / p["jobs"] > 0.2:
                probs.append(f"phase '{p['phase']}': {p['fail']}/{p['jobs']} Jobs fehlgeschlagen")
        if res.get("mem_avail_min_gib") is not None and res["mem_avail_min_gib"] < min_mem:
            probs.append(f"MemAvailable {res['mem_avail_min_gib']} GiB < {min_mem} GiB Floor")
        for k in deg_keys:
            for key, val in (degrade.get(k) or {}).items():
                if val is None:
                    continue
                limit = warn_limit if "tok_s" in key or "ttft" in key else 50.0
                if val > limit:
                    wrn.append(f"{k}: {key} +{val}% (Limit {limit}%)")
        return probs, wrn

    def verdict_of(probs: list, wrn: list) -> str:
        return "FAIL" if probs else ("WARN" if wrn else "PASS")

    seq_phases_deg = [p.get("phase") for p in seq_ph if p.get("phase") not in ("llm", "audio")]
    full_phases_deg = [p.get("phase") for p in full_ph if p.get("phase") not in ("llm", "audio")]
    sp, sw = adjudicate(seq_ph, seq.get("resources") or {}, seq_phases_deg)
    fp, fw = adjudicate(full_ph, full.get("resources") or {}, full_phases_deg)
    merged["runs"] = [
        {"stamp": seq.get("stamp"), "verdict": seq.get("verdict"),
         "verdict_recomputed": verdict_of(sp, sw),
         "phases": [p.get("phase") for p in seq_ph],
         "jobs": sum(p.get("jobs", 0) for p in seq_ph),
         "warnings": seq.get("warnings", []), "warnings_recomputed": sw},
        {"stamp": full.get("stamp"), "verdict": full.get("verdict"),
         "verdict_recomputed": verdict_of(fp, fw),
         "phases": [p.get("phase") for p in full_ph],
         "jobs": sum(p.get("jobs", 0) for p in full_ph),
         "warnings": full.get("warnings", []), "warnings_recomputed": fw},
    ]

    problems = sp + fp
    warns = sw + fw
    merged["problems"] = problems
    merged["warnings"] = warns
    merged["verdict"] = verdict_of(problems, warns)
    merged["verdict_policy"] = {"min_mem_gib": min_mem, "warn_degrade_pct": warn_limit,
                                "note": "recomputed by merge_mix under current policy"}

    if out is None:
        mix_root = os.path.dirname(os.path.dirname(os.path.abspath(seq_path)))
        out = os.path.join(mix_root, "latest", "mix-summary.json")
    os.makedirs(os.path.dirname(out), exist_ok=True)
    with open(out, "w", encoding="utf-8") as f:
        json.dump(merged, f, indent=2, ensure_ascii=False)
        f.write("\n")

    print(f"merged → {out}")
    print(f"  stamp      : {merged['stamp']}")
    print(f"  phases     : {[p['phase'] for p in phases]}")
    print(f"  baselines  : {baselines}")
    print(f"  degradation: {degrade}")
    print(f"  verdict    : {merged.get('verdict')} (seq: {merged['seq_verdict']})")
    return 0


if __name__ == "__main__":
    sys.exit(main())