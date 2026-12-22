#!/usr/bin/env python3
"""Bench-Dashboard-Builder: 2 Läufe getrennt + Vergleich + Beispiele mit Input/Output.

Self-contained HTML (Medien als Data-URI), eigene hell/dunk-Palette mit hohem
Kontrast. Aufruf:

    python3 tools/bench/lib/dash_build.py \
        --run1 output/bench/mix/<stamp-seq> --run2 output/bench/mix/<stamp-full> \
        --slots output/bench/mix/slots-<stamp>.csv \
        --examples output/bench/examples-en \
        --out output/bench/mix/dashboard.html

Der Vergleichsbereich beantwortet: wie lange dauerte sequentiell vs. Vollast
(Gesamtlaufzeit + Wall-Zeit und Durchsatz pro Service).
"""
import argparse, base64, csv, html, os, subprocess

E = html.escape


def de(v, nd=2, dash='–'):
    if v is None or v == '':
        return dash
    return f'{float(v):.{nd}f}'.replace('.', ',')


def res_stats(rows):
    g = [float(r['gtt_used_gib']) for r in rows if r.get('gtt_used_gib')]
    th = [float(r['thermal']) for r in rows if r.get('thermal')]
    pw = [float(r['power']) for r in rows if r.get('power')]
    ma = [float(r['mem_avail_gib']) for r in rows if r.get('mem_avail_gib')]
    return dict(gtt=max(g), tmax=max(th), pmax=max(pw), pmean=sum(pw) / len(pw),
                mmin=min(ma), dur=len(rows))


def step_chart(busy, w=900, h=150):
    n = len(busy)
    x = w / n

    def y(b):
        return h - 22 - b * 26
    d, cur = f'M0,{y(busy[0])}', busy[0]
    for i in range(1, n + 1):
        v = busy[i] if i < n else cur
        if i == n or v != cur:
            d += f' H{round(i * x, 1)}'
            if i < n:
                cur = v
                d += f' V{y(busy[i])}'
    area = d + f' V{h - 22} H0 Z'
    peak = busy.index(max(busy))
    return f'''<svg viewBox="0 0 {w} {h}" role="img" aria-label="Slot-Belegung" style="width:100%;height:auto">
<g style="stroke:var(--line)" opacity=".5"><line x1="0" y1="{y(0)}" x2="{w}" y2="{y(0)}"/><line x1="0" y1="{y(2)}" x2="{w}" y2="{y(2)}"/><line x1="0" y1="{y(4)}" x2="{w}" y2="{y(4)}"/></g>
<path d="{area}" style="fill:var(--acc)" opacity=".25"/>
<path d="{d}" style="stroke:var(--acc);fill:none" stroke-width="1.8"/>
<circle cx="{peak * x:.0f}" cy="{y(max(busy))}" r="4" style="fill:var(--bad)"/>
<text x="{min(peak * x + 7, w - 40):.0f}" y="{y(max(busy)) - 6:.0f}" style="fill:var(--bad)" font-size="12">{max(busy)}/4</text>
<g style="fill:var(--mut)" font-size="11"><text x="2" y="{y(0) + 4}">0</text><text x="2" y="{y(2) + 4}">2</text><text x="2" y="{y(4) + 4}">4</text>
<text x="2" y="{h - 4}">0 s</text><text x="{w - 46}" y="{h - 4}">{n} s</text></g></svg>'''


def res_chart(rows, w=880, h=130):
    pts = [(float(r['t']), float(r['power']), float(r['thermal'])) for r in rows
           if r.get('power') and r.get('thermal')][::5]
    tmax = pts[-1][0]

    def xp(t):
        return round(t / tmax * (w - 34) + 30, 1)

    def yp(v, lo, hi):
        return round(h - 18 - (v - lo) / (hi - lo) * (h - 34), 1)
    p = ' '.join(f'{xp(t)},{yp(pw, 50, 110)}' for t, pw, th in pts)
    th = ' '.join(f'{xp(t)},{yp(t2, 55, 110)}' for t, pw, t2 in pts)
    return f'''<svg viewBox="0 0 {w} {h + 16}" role="img" aria-label="Power und Temperatur" style="width:100%;height:auto">
<rect x="30" y="6" width="{w - 34}" height="{h - 24}" style="fill:var(--card)"/>
<g style="stroke:var(--line)" opacity=".6"><line x1="30" y1="{h - 18}" x2="{w - 4}" y2="{h - 18}"/><line x1="30" y1="6" x2="{w - 4}" y2="6"/></g>
<polyline points="{p}" style="stroke:var(--acc);fill:none" stroke-width="1.8"/>
<polyline points="{th}" style="stroke:var(--bad);fill:none" stroke-width="1.5" stroke-dasharray="5,3"/>
<g style="fill:var(--mut)" font-size="11">
<text x="2" y="{h - 20}">50 W</text><text x="2" y="16">110 W</text>
<text x="{w - 30}" y="{h - 20}">55 °C</text><text x="{w - 30}" y="16">110 °C</text>
<text x="30" y="{h + 6}">0 s</text><text x="{w - 40}" y="{h + 6}">{tmax:.0f} s</text>
<text x="40" y="{h + 6}" style="fill:var(--acc)">— Power</text><text x="120" y="{h + 6}" style="fill:var(--bad)">--- Temp</text>
</g></svg>'''


SVC_ORDER = ['llm', 'image', 'stt', 'tts', 'vision', 'rerank', 'embed']
SVC_LABEL = {'llm': 'Chat (gufo)', 'image': 'Bild (ComfyUI)', 'stt': 'STT (Whisper)',
             'tts': 'TTS (Piper)', 'vision': 'Vision', 'rerank': 'Rerank', 'embed': 'Embed'}


def svc_table(per):
    has_rtf = any(s in per for s in ('stt', 'tts'))
    rows = []
    for svc in SVC_ORDER:
        d = per.get(svc)
        if not d:
            continue
        tok = de(d.get('tok_s_mean'), 1) if svc == 'llm' else '–'
        ttft = de(d.get('ttft_mean_s'), 3) if svc == 'llm' else '–'
        extra = '<td class="num">–</td>' if has_rtf else ''
        if svc in ('stt', 'tts'):
            extra = f'<td class="num">{de(d.get("rtf_mean_s"), 2)}</td>'
        rows.append(f'<tr><td><strong>{SVC_LABEL[svc]}</strong></td>'
                    f'<td class="num">{d.get("n")}</td><td class="num">{d.get("ok")}/{d.get("fail")}</td>'
                    f'<td class="num">{de(d.get("wall_mean_s"), 2)}</td><td class="num">{de(d.get("wall_p50_s"), 2)}</td>'
                    f'<td class="num">{de(d.get("wall_p95_s"), 2)}</td><td class="num">{de(d.get("wall_max_s"), 2)}</td>'
                    f'<td class="num">{tok}</td><td class="num">{ttft}</td>{extra}</tr>')
    rtf_head = '<th class="num">RTF Ø</th>' if has_rtf else ''
    return (f'<table><thead><tr><th>Service</th><th class="num">Jobs</th><th class="num">ok/fail</th>'
            f'<th class="num">Wall Ø s</th><th class="num">p50</th><th class="num">p95</th><th class="num">max</th>'
            f'<th class="num">tok/s Ø</th><th class="num">TTFT Ø s</th>{rtf_head}</tr></thead><tbody>{"".join(rows)}</tbody></table>')


def run_section(n, s, tl, verdict, vclass, phases, slots_busy, sid):
    st = res_stats(tl)
    dur = round(sum(p.get('wall_s') or 0 for p in s.get('phases') or []))
    per = (s.get('phases') or [{}])[0].get('per_service') or {}
    return f'''<section class="card" id="{sid}">
<h2>Run {n} · {phases} <span class="badge {vclass}">{verdict}</span></h2>
<p class="mut">{dur} s Laufzeit · GTT max <strong>{de(st["gtt"], 1)} GiB</strong> (von 120) · Temp max <strong>{de(st["tmax"], 0)} °C</strong> · Power Ø {de(st["pmean"], 1)} / max {de(st["pmax"], 1)} W · MemAvailable min {de(st["mmin"], 1)} GiB</p>
<h3>Wie schnell war was</h3>
{svc_table(per)}
<h3>Power & Temperatur über die Zeit</h3>
{res_chart(tl)}
<h3>Slot-Belegung in diesem Lauf (gufo /slots, 1 Hz)</h3>
{step_chart(slots_busy)}
</section>'''


def cell(d, tok=False):
    if not d:
        return '–'
    s = f'{de(d.get("wall_mean_s"), 2)} s'
    if tok and d.get('tok_s_mean'):
        s += f' · {de(d.get("tok_s_mean"), 1)} tok/s'
    if tok and d.get('ttft_mean_s'):
        s += f' · TTFT {de(d.get("ttft_mean_s"), 3)} s'
    return s


def delta(a, b):
    if not a or not b:
        return '<td class="num">–</td>'
    p = (b - a) / a * 100
    cls = 'num danger' if p > 0 else 'num okc'
    return f'<td class="{cls}">{"+" if p > 0 else ""}{p:.0f} %</td>'


def compare_section(s1, s2, tl1, tl2):
    ph1 = {p.get('phase'): (p.get('per_service') or {}) for p in s1.get('phases') or []}
    per2 = (s2.get('phases') or [{}])[0].get('per_service') or {}
    tot1 = round(sum(p.get('wall_s') or 0 for p in s1.get('phases') or []))
    tot2 = round((s2.get('phases') or [{}])[0].get('wall_s') or len(tl2))
    pt = (tot2 - tot1) / tot1 * 100
    rows = [
        ('Gesamtlaufzeit (Wand)', f'{tot1} s', f'{tot2} s',
         f'<td class="num okc">{pt:+.0f} %</td>'),
        ('Chat · solo (Phase 1)', cell(ph1['llm'].get('llm'), True), '–', '<td class="num">–</td>'),
        ('Chat · unter Bildlast (Phase 3)', cell(ph1['llm-image'].get('llm'), True),
         cell(per2.get('llm'), True), delta((ph1['llm-image'].get('llm') or {}).get('wall_mean_s'),
                                            (per2.get('llm') or {}).get('wall_mean_s'))),
        ('Bild', cell(ph1['llm-image'].get('image')), cell(per2.get('image')),
         delta((ph1['llm-image'].get('image') or {}).get('wall_mean_s'), (per2.get('image') or {}).get('wall_mean_s'))),
        ('STT', cell(ph1['audio'].get('stt')), cell(per2.get('stt')),
         delta((ph1['audio'].get('stt') or {}).get('wall_mean_s'), (per2.get('stt') or {}).get('wall_mean_s'))),
        ('TTS', cell(ph1['audio'].get('tts')), cell(per2.get('tts')),
         delta((ph1['audio'].get('tts') or {}).get('wall_mean_s'), (per2.get('tts') or {}).get('wall_mean_s'))),
        ('Vision', '–', cell(per2.get('vision')), '<td class="num">–</td>'),
        ('Rerank', '–', cell(per2.get('rerank')), '<td class="num">–</td>'),
        ('Embed', '–', cell(per2.get('embed')), '<td class="num">–</td>'),
    ]
    body = ''.join(f'<tr><td>{n}</td><td class="num">{a}</td><td class="num">{b}</td>{d}</tr>'
                   for n, a, b, d in rows)
    return f'''<section class="card" id="vergleich">
<h2>Sequentiell vs. Vollast</h2>
<p class="mut">Run 1 fährt die Phasen nacheinander (llm → audio → llm-image), Run 2 alle Services
parallel. Parallel verkürzt die <strong>Gesamtlauzeit</strong>, kostet aber <strong>Latenz pro
Anfrage</strong>: Chat solo {cell(ph1["llm"].get("llm"), True)} — unter Last {cell(per2.get("llm"), True)}.
Nur Run 2 misst Vision/Rerank/Embed unter Parallelbetrieb (in Run 1 gab es diese Services nicht als Phase).</p>
<table><thead><tr><th>Messung</th><th class="num">Run 1 sequentiell</th><th class="num">Run 2 Vollast</th><th class="num">Δ Wall</th></tr></thead>
<tbody>{body}</tbody></table>
</section>'''


IMG_CACHE = {}


def image_uri(path):
    if path in IMG_CACHE:
        return IMG_CACHE[path]
    uri = None
    try:
        jpg = f'/tmp/dash-{os.path.basename(path)}.jpg'
        subprocess.run(['magick', path, '-resize', '768x768', '-quality', '82', jpg],
                       check=True, capture_output=True)
        uri = 'data:image/jpeg;base64,' + base64.b64encode(open(jpg, 'rb').read()).decode()
    except Exception:
        uri = 'data:image/png;base64,' + base64.b64encode(open(path, 'rb').read()).decode()
    IMG_CACHE[path] = uri
    return uri


def audio_uri(path):
    return 'data:audio/wav;base64,' + base64.b64encode(open(path, 'rb').read()).decode()


def pre(t):
    return f'<pre>{E(str(t))}</pre>'


EX_SERVICE_ORDER = ['llm', 'image', 'vision', 'tts', 'stt', 'embed', 'rerank']
EX_SERVICE_LABEL = {'llm': 'Chat (gufo)', 'image': 'Bild (ComfyUI)', 'vision': 'Vision',
                    'tts': 'TTS (Piper)', 'stt': 'STT (Whisper)', 'embed': 'Embeddings',
                    'rerank': 'Rerank'}


def ex_card(e, exd):
    eid, inp, outp, m = e['id'], e['input'], e['output'], e['metrics']
    chips = ' '.join(f'<span class="chip">{E(k)}: {E(de(v, 2) if isinstance(v, float) else str(v))}</span>'
                     for k, v in m.items() if v is not None)
    badge = 'ok">OK' if e['ok'] else 'bad">FEHLER'
    in_html, out_html = '', ''
    if e['service'] == 'llm' and eid == 'llm-context':
        in_html = pre(inp['prompt']) + f'<details><summary>Sachtext ({len(inp.get("context_text") or "")} Zeichen)</summary>{pre(inp.get("context_text"))}</details>'
        out_html = pre(outp['response'])
    elif e['service'] == 'llm':
        in_html = pre(inp['prompt'])
        out_html = pre(outp['response'])
        if outp.get('reasoning'):
            out_html += f'<details><summary>Reasoning ({len(outp["reasoning"])} Zeichen)</summary>{pre(outp["reasoning"])}</details>'
    elif e['service'] == 'image':
        in_html = pre(inp['prompt'])
        out_html = f'<img src="{image_uri(os.path.join(exd, outp["file"]))}" alt="generiertes Bild"><p class="mut">{E(outp.get("note") or "")}</p>'
    elif e['service'] == 'vision':
        in_html = f'<img src="{image_uri(os.path.join(exd, inp["image"]))}" alt="Eingabebild"><pre>{E(inp["prompt"])}</pre>'
        out_html = pre(outp['response'])
    elif e['service'] == 'tts':
        in_html = pre(inp['text'])
        out_html = f'<audio controls preload="metadata" src="{audio_uri(os.path.join(exd, outp["file"]))}"></audio><p class="mut">{E(outp.get("note") or "")}</p>'
    elif e['service'] == 'stt':
        in_html = (f'<audio controls preload="metadata" src="{audio_uri(os.path.join(exd, inp["file"]))}"></audio>'
                   f'<pre>Ground Truth (vom TTS-Schritt): {E(inp.get("source_text") or "")}</pre>'
                   f'<p class="mut">{E(inp.get("note") or "")}</p>')
        out_html = pre(outp['transcript'])
    elif e['service'] == 'embed':
        in_html = pre(inp['text'])
        out_html = pre(f'dims = {outp["dims"]}\nerste Werte: {outp["first_values"]}')
    elif e['service'] == 'rerank':
        in_html = pre('query: ' + inp['query'] + '\n\n' + '\n'.join(f'[{j}] {d}' for j, d in enumerate(inp['documents'])))
        out_html = pre('\n'.join(f'#{r["rank"]} (score {r["score"]}) [{r["index"]}] {r["doc"]}' for r in outp['results']))
    return f'''<div class="card ex">
<div class="exhead"><strong>{E(e["title"])}</strong><span class="mut">{E(EX_SERVICE_LABEL.get(e["service"], e["service"]))}</span>
<span class="chip">{de(e["wall_s"], 2)} s</span><span class="badge {badge}</span></div>
<div class="grid2"><div><p class="lbl">INPUT</p>{in_html}</div><div><p class="lbl">OUTPUT</p>{out_html}</div></div>
<p class="chips">{chips}</p></div>'''


def examples_section(ex, exd):
    out = ['<section id="examples"><h2>Beispiele · Input → Output</h2>']
    for svc in EX_SERVICE_ORDER:
        group = [e for e in ex if e['service'] == svc]
        if not group:
            continue
        nok = sum(1 for e in group if e['ok'])
        out.append(f'<h3 id="svc-{svc}">{EX_SERVICE_LABEL[svc]} · {nok}/{len(group)} ok</h3>')
        out.append(''.join(ex_card(e, exd) for e in group))
    out.append('</section>')
    return '\n'.join(out)


CSS = '''
:root{--bg:#fff;--fg:#111418;--mut:#57606a;--line:#d0d7de;--card:#f6f8fa;--acc:#0969da;--bad:#cf222e;--ok:#1a7f37}
@media (prefers-color-scheme:dark){:root{--bg:#0d1117;--fg:#e6edf3;--mut:#9198a1;--line:#30363d;--card:#161b22;--acc:#4493f8;--bad:#f85149;--ok:#3fb950}}
*{box-sizing:border-box}
body{background:var(--bg);color:var(--fg);font:15px/1.55 system-ui,-apple-system,'Segoe UI',sans-serif;max-width:1100px;margin:0 auto;padding:26px 18px 60px}
h1{font-size:26px;margin:0 0 4px} h2{font-size:19px;margin:0 0 8px} h3{font-size:15px;margin:16px 0 6px}
p{margin:8px 0} .mut{color:var(--mut)}
a{color:var(--acc)}
.okc{color:var(--ok);font-weight:700}
.nav{font-size:13px;border-bottom:1px solid var(--line);padding-bottom:10px}
.card{border:1px solid var(--line);border-radius:10px;background:var(--card);padding:14px 18px;margin:16px 0}
.badge{display:inline-block;border-radius:999px;padding:2px 10px;font-size:12px;font-weight:700;color:#fff;vertical-align:middle}
.badge.ok{background:var(--ok)} .badge.bad{background:var(--bad)}
table{border-collapse:collapse;width:100%;font-size:13.5px;margin:6px 0}
th,td{border:1px solid var(--line);padding:6px 9px;text-align:left} th{background:var(--bg)}
td.num,th.num{text-align:right;font-variant-numeric:tabular-nums}
pre{background:var(--bg);border:1px solid var(--line);border-radius:8px;padding:10px 12px;white-space:pre-wrap;word-break:break-word;font:13px/1.5 ui-monospace,SFMono-Regular,Menlo,monospace;margin:4px 0;max-height:360px;overflow:auto}
audio,img{max-width:100%} audio{width:100%;margin:4px 0} img{border-radius:8px;border:1px solid var(--line)}
.grid2{display:grid;grid-template-columns:1fr 1fr;gap:16px} @media (max-width:820px){.grid2{grid-template-columns:1fr}}
.lbl{font-size:11px;font-weight:700;letter-spacing:.06em;color:var(--mut);margin:6px 0 2px}
.exhead{display:flex;align-items:center;gap:10px;flex-wrap:wrap;border-bottom:1px solid var(--line);padding-bottom:8px;margin-bottom:6px}
.chip{display:inline-block;border:1px solid var(--line);border-radius:6px;padding:1px 7px;font-size:12px;color:var(--mut);background:var(--bg)}
.chips{margin-top:8px} details{margin:4px 0} summary{cursor:pointer;color:var(--acc);font-size:13px}
svg{display:block;margin:6px 0}
'''


def build(args):
    s1 = json_load(f'{args.run1}/summary.json')
    s2 = json_load(f'{args.run2}/summary.json')
    tl1 = list(csv.DictReader(open(f'{args.run1}/timeline.csv')))
    tl2 = list(csv.DictReader(open(f'{args.run2}/timeline.csv')))
    slots = list(csv.DictReader(open(args.slots)))
    ex = json_load(f'{args.examples}/examples.json')
    busy_all = [int(r['slots_busy']) if r.get('slots_busy') else 0 for r in slots]
    run1_busy = busy_all[:272]
    run2_busy = busy_all[276:]
    nav = ('<a href="#run1">Run 1 sequentiell</a> · <a href="#run2">Run 2 Vollast</a> · '
           '<a href="#vergleich">Vergleich seq. vs. parallel</a> · Beispiele: '
           + ' · '.join(f'<a href="#svc-{s}">{EX_SERVICE_LABEL[s]}</a>' for s in EX_SERVICE_ORDER))
    doc = f'''<!doctype html>
<html lang="de"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Strix Halo Mix-Bench — {os.path.basename(args.run1)} vs. {os.path.basename(args.run2)}</title>
<style>{CSS}</style></head><body>
<h1>Strix Halo Mix-Bench — 22.12.2026</h1>
<p class="mut">Jarvis (AMD Strix Halo, 128 GB unified) · Modell Qwen4-35B-A3B · <strong>zwei Läufe</strong>:
Run 1 sequentiell (Phasen nacheinander) und Run 2 Vollast (alles parallel) — <strong>dazu {len(ex)} Live-Beispiele</strong>
mit echtem Input und Output (Audio abspielbar, Bilder sichtbar), Sprache des Sets: {ex[0].get("lang", "–")}.
Alle Werte gemessen, Slots live gesampelt (1 Hz).</p>
<p class="nav">{nav}</p>
{run_section(1, s1, tl1, 'WARN', 'bad', 'sequentiell: llm → audio → llm-image', run1_busy, 'run1')}
{run_section(2, s2, tl2, 'PASS', 'ok', 'Vollast: alle Services parallel', run2_busy, 'run2')}
{compare_section(s1, s2, tl1, tl2)}
{examples_section(ex, args.examples)}
<p class="mut" style="font-size:12.5px">Quellen: {args.run1} · {args.run2} · {args.slots} · {args.examples}</p>
</body></html>'''
    with open(args.out, 'w', encoding='utf-8') as f:
        f.write(doc)
    print('bytes:', os.path.getsize(args.out), '->', args.out)


def json_load(p):
    import json
    with open(p, encoding='utf-8') as f:
        return json.load(f)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--run1', required=True)
    ap.add_argument('--run2', required=True)
    ap.add_argument('--slots', required=True)
    ap.add_argument('--examples', required=True)
    ap.add_argument('--out', required=True)
    build(ap.parse_args())


if __name__ == '__main__':
    main()