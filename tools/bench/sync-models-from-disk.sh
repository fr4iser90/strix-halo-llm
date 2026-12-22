#!/usr/bin/env bash
# Sync models-*.ini from files under ./models/ (prune missing, add new GGUFs).
#
#   ./bench sync-models
#   ./bench sync-models --dry-run
#   ./bench sync-models --touch-sticky
#
# models.ini (chat): bootstrap from presets/ini/ if missing; otherwise only
# prune missing paths with --touch-sticky (does not auto-pick chat sections).
# models-embeddings.ini / models-extractor.ini: auto-synced from the disk tree.
# Live models*.ini are gitignored — see engines/llama-cpp/presets/ini/README.md.
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
ROOT="$(cd "$SCRIPT_DIR/../.." && pwd)"
# shellcheck source=lib/python.sh
source "$SCRIPT_DIR/lib/python.sh"

DRY=0
PRUNE=1
TOUCH_STICKY=0
MODELS_ROOT="${MODELS_ROOT:-$ROOT/models}"
MODELS_DIR="${MODELS_DIR:-$MODELS_ROOT/gguf}"
INI_DIR="${LLAMA_INI_DIR:-$ROOT/engines/llama-cpp}"

usage() {
  cat <<'EOF'
Usage: ./bench sync-models [options]

Scan MODELS_DIR/**/*.gguf (default ./models/gguf) and update INIs:
  models-embeddings.ini   embeddings/
  models-extractor.ini    extractor/
  models.ini              bootstrap from engines/llama-cpp/presets/ini/ if missing;
                          otherwise only prune dead paths (--touch-sticky)

Live models*.ini are gitignored — templates: engines/llama-cpp/presets/ini/.

Options:
  --dry-run         show plan, write nothing
  --no-prune        keep INI sections even if GGUF missing
  --touch-sticky    also prune dead chat sections in models.ini
  --models-dir DIR  default $MODELS_ROOT/gguf
  -h|--help

After sync:
  ./stack up llama && ./bench smoke
EOF
}

while [[ $# -gt 0 ]]; do
  case "$1" in
    --dry-run) DRY=1; shift ;;
    --no-prune) PRUNE=0; shift ;;
    --touch-sticky) TOUCH_STICKY=1; shift ;;
    --models-dir) shift; MODELS_DIR="${1:?}"; shift ;;
    -h|--help) usage; exit 0 ;;
    *) echo "unknown: $1" >&2; usage; exit 1 ;;
  esac
done

[[ -d "$MODELS_DIR" ]] || { echo "missing models dir: $MODELS_DIR" >&2; exit 1; }

# Bootstrap chat INI from presets so forks are not blocked (never overwrite).
EX_INI="$ROOT/engines/llama-cpp/presets/ini"
if [[ "$DRY" -eq 0 ]]; then
  mkdir -p "$INI_DIR"
  if [[ ! -f "$INI_DIR/models.ini" && -f "$EX_INI/models.ini" ]]; then
    cp "$EX_INI/models.ini" "$INI_DIR/models.ini"
    echo "bootstrapped $INI_DIR/models.ini ← presets/ini/models.ini (edit paths, then re-run if needed)"
  fi
fi

bench_python - "$INI_DIR" "$MODELS_DIR" "$DRY" "$PRUNE" "$TOUCH_STICKY" <<'PY'
import re, sys
from pathlib import Path

root = Path(sys.argv[1])
models_dir = Path(sys.argv[2])
dry = sys.argv[3] == "1"
prune = sys.argv[4] == "1"
touch_sticky = sys.argv[5] == "1"

def container_path(host: Path) -> str:
    rel = host.relative_to(models_dir).as_posix()
    return f"/models/{rel}"

def parse_ini(path: Path):
    if not path.is_file():
        return [], {}
    order, sections, header = [], {}, []
    cur = None
    saw_section = False
    for raw in path.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if not saw_section and (not line or line.startswith(";")):
            header.append(raw)
            continue
        if line.startswith("[") and line.endswith("]"):
            saw_section = True
            cur = line[1:-1].strip()
            if cur not in sections:
                sections[cur] = []
                order.append(cur)
            continue
        if cur is None:
            header.append(raw)
            continue
        if not line or line.startswith(";") or "=" not in line:
            continue
        k, _, v = line.partition("=")
        k, v = k.strip(), v.strip()
        sections[cur] = [(kk, vv) for kk, vv in sections[cur] if kk != k]
        sections[cur].append((k, v))
    return order, sections, header

def write_ini(path: Path, header, order, sections, banner_lines):
    lines = list(banner_lines) + [""]
    for name in order:
        lines.append(f"[{name}]")
        for k, v in sections[name]:
            lines.append(f"{k} = {v}")
        lines.append("")
    text = "\n".join(lines)
    if not text.endswith("\n"):
        text += "\n"
    if dry:
        print(f"DRY {path.name}: {len(order)} section(s)")
        return
    path.write_text(text, encoding="utf-8")
    print(f"wrote {path.name}: {len(order)} section(s)")

# Discover GGUFs
all_gguf = sorted(models_dir.rglob("*.gguf"))
# skip incomplete multipart shards except -00001-of-
primaries = []
for p in all_gguf:
    name = p.name
    if re.search(r"-0{2,}[2-9]\d*-of-\d+\.gguf$", name, re.I):
        continue  # non-first shard
    low = name.lower()
    if low.startswith("mmproj") or "-mmproj-" in low or low.startswith("mmproj-"):
        continue
    if low.startswith("mtp-"):
        continue
    primaries.append(p)

def merge_preserve(old_pairs, new_pairs):
    if not old_pairs:
        return new_pairs
    old = dict(old_pairs)
    out = []
    seen = set()
    for k, v in new_pairs:
        if k in old and k in ("np", "c", "b", "ub", "ctk", "ctv", "spec-draft-n-max", "fit", "fa", "jinja", "ngl"):
            out.append((k, old[k]))
        else:
            out.append((k, v))
        seen.add(k)
    for k, v in old_pairs:
        if k not in seen and k not in ("load-on-startup",):
            # keep exotic keys
            if k not in ("model", "mmproj", "model-draft"):
                out.append((k, v))
    return out

# --- embeddings ---
emb_path = root / "models-embeddings.ini"
emb_order, emb_sec, emb_header = parse_ini(emb_path)
emb_banner = ["; Embeddings — AUTO-SYNCED by ./bench sync-models", ";"]
new_e_order, new_e = [], {}
for p in primaries:
    if "embeddings" not in p.parts:
        continue
    stem = p.name.replace(".gguf", "")
    old = emb_sec.get(stem, [])
    pairs = [
        ("model", container_path(p)),
        ("embeddings", "true"),
        ("ngl", "99"),
        ("c", "8192"),
        ("b", "512"),
    ]
    # preserve load-on-startup if set
    if dict(old).get("load-on-startup"):
        pairs.append(("load-on-startup", dict(old)["load-on-startup"]))
    new_e[stem] = merge_preserve(old, pairs) if old else pairs
    new_e_order.append(stem)
# keep first as load-on-startup if none
if new_e_order and not any(dict(new_e[n]).get("load-on-startup") for n in new_e_order):
    pairs0 = list(new_e[new_e_order[0]])
    pairs0.append(("load-on-startup", "true"))
    new_e[new_e_order[0]] = pairs0
write_ini(emb_path, emb_header, new_e_order, new_e, emb_banner)

# --- extractor ---
ext_path = root / "models-extractor.ini"
ext_order, ext_sec, ext_header = parse_ini(ext_path)
ext_banner = [
    "; Schema / knowledge extractor — AUTO-SYNCED by ./bench sync-models",
    "; Section id kept stable when possible (agents-k1).",
]
new_x_order, new_x = [], {}
ext_files = [p for p in primaries if "extractor" in p.parts]
for p in ext_files:
    stem = p.name.replace(".gguf", "")
    name = "agents-k1" if "Agents-K1" in stem else stem
    old = ext_sec.get(name) or ext_sec.get(stem) or []
    pairs = [
        ("model", container_path(p)),
        ("ngl", "99"),
        ("fa", "on"),
        ("jinja", "1"),
        ("ctk", "q8_0"),
        ("ctv", "q8_0"),
        ("np", "2"),
        ("c", "16384"),
        ("b", "64"),
        ("ub", "256"),
        ("load-on-startup", "true"),
    ]
    new_x[name] = merge_preserve(old, pairs) if old else pairs
    new_x_order.append(name)
write_ini(ext_path, ext_header, new_x_order, new_x, ext_banner)

# --- chat prune only (models.ini — no auto-add; edit/preset by hand) ---
def prune_sticky(path: Path, label: str):
    if not touch_sticky:
        print(f"sticky {path.name}: untouched (use --touch-sticky to prune missing)")
        return
    order, sec, header = parse_ini(path)
    new_o, new_s, removed = [], {}, []
    for name in order:
        d = dict(sec[name])
        mp = d.get("model", "")
        host = models_dir / mp[len("/models/"):] if mp.startswith("/models/") else None
        if host and host.is_file():
            new_s[name] = sec[name]
            new_o.append(name)
        else:
            removed.append(name)
    if dry:
        print(f"DRY sticky {path.name}: keep={len(new_o)} prune={removed}")
        return
    if not removed:
        print(f"sticky {path.name}: ok")
        return
    banner = [
        f"; Sticky ({label}) — pruned missing GGUFs by ./bench sync-models --touch-sticky",
        ";",
    ]
    write_ini(path, header, new_o, new_s, banner)
    for r in removed:
        print(f"    sticky - {r}")

prune_sticky(root / "models.ini", "chat :11535")

print("done." + (" (dry-run)" if dry else ""))
print("Next: ./stack up llama && ./bench smoke")
PY