"""Propose the role tags job.json needs, from the built graph. Prints JSON; does not write job.json.

  python roles.py [--job <folder>]

Proposes per job: pe_bars, dc_commons, ac_neutral_bars, disconnect (+ load/line pins), main_breaker;
per panel: safety_relay, bus_relay; plus FLA texts found on the drawing. Confirm
with the user before writing them into job.json.
"""
import re, sys, os, json, collections
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import cfg
import pymupdf

def bare(p):
    m = re.match(r'^(.*?)(?:\[(.*?)\])?:(.*)$', p)
    return (m.group(1), m.group(2), m.group(3)) if m else (p, None, None)

out = dict(nets={}, panels={}, fla_text={})
pe_anchor = set(); pe = collections.Counter(); zero = collections.Counter(); neut = collections.Counter()
for p in cfg.PANELS:
    g = cfg.load(f'{p}_graph.json'); D = g['devices']; N = {n['id']: n for n in g['nets']}
    cat = lambda t: D.get(t, {}).get('category')
    for w in g['wires']:
        devs = [e.get('device') for e in w['ends'] if e.get('device')]
        pins = [(e.get('device'), e.get('pin')) for e in w['ends'] if e.get('device')]
        if w['color'] in ('Green-Yellow', 'GreenYellow', 'Green'):
            for d in devs:
                if cat(d) in ('terminal_strip', 'distribution_block'): pe[d] += 1
        if any(cat(d) == 'power_supply' and pn in ('-', 'DC-', '0V') for d, pn in pins):
            for d in devs:
                if cat(d) in ('distribution_block', 'terminal_strip'): zero[d] += 1
        if any(cat(d) == 'power_supply' and pn in ('N', 'N/-') for d, pn in pins) or w['color'] == 'White':
            for d in devs:
                if cat(d) == 'distribution_block': neut[d] += 1
    for n in g['nets']:
        if any(bare(x)[0].startswith('ENC') or (bare(x)[0] == cfg.SUPPLY and bare(x)[2] in ('G', 'PE', 'GND')) for x in n['pins']):
            for x in n['pins']:
                if cat(bare(x)[0]) in ('terminal_strip', 'distribution_block'): pe_anchor.add(bare(x)[0])
    dis = [t for t, d in D.items() if d['category'] == 'disconnect']
    if dis:
        t = dis[0]
        out['nets']['disconnect'] = t
        # load side = pins whose nets reach a breaker line pin
        load, line = [], []
        for pin in D[t]['pins']:
            nets = [n for n in g['nets'] if f'{t}:{pin}' in n['pins']]
            other = [bare(x) for n in nets for x in n['pins'] if not x.startswith(t + ':')]
            if any(cat(d) == 'circuit_breaker' for d, _, _ in other): load.append(pin)
            elif any(d == cfg.SUPPLY for d, _, _ in other): line.append(pin)
        out['nets']['disconnect_load_pins'] = sorted(load, key=lambda s: (len(s), s)); out['nets']['disconnect_line_pins'] = sorted(line, key=lambda s: (len(s), s))
        first = sorted({bare(x)[0] for n in g['nets'] if any(x.startswith(t + ':') and bare(x)[2] in load for x in n['pins']) for x in n['pins'] if cat(bare(x)[0]) == 'circuit_breaker'}, key=cfg.num)
        if first: out['nets']['main_breaker'] = first[0]
    pp = {}
    sr = [t for t, d in D.items() if cfg.first_part(d).get('kind') == 'safety_relay' or re.search(r'safety relay|PSR|safety', ' '.join(b['description'] for b in d.get('bom', [])), re.I)]
    if sr:
        k = sr[0]; pp['safety_relay'] = k
        outs = [n for n in g['nets'] if any(x.startswith(k + ':') and bare(x)[2] in ('14', '24', '34', '44') for x in n['pins'])]
        coils = sorted({bare(x)[0] for n in outs for x in n['pins'] if cat(bare(x)[0]) == 'relay' and bare(x)[2] == 'A1' and bare(x)[0] != k}, key=cfg.num)
        if coils: pp['bus_relay'] = coils[0]
        if len(coils) > 1: pp['bus_relay_candidates'] = coils
    out['panels'][p] = pp
    doc = pymupdf.open(cfg.job_path(cfg.panel(p)['schematic']))
    pages = cfg.panel(p).get('pages') or len(doc)
    for i in range(pages if isinstance(pages, int) else max(pages)):
        for m in re.finditer(r'(?:FLA|F\.L\.A\.?)\s*[:=]?\s*(\d+(?:\.\d+)?)\s*A?|(\d+(?:\.\d+)?)\s*A\s*FLA', doc[i].get_text('text')):
            out['fla_text'].setdefault(p, []).append(dict(sheet=i + 1, text=m.group(0).strip()))
out['nets']['pe_bars'] = sorted(pe_anchor or [t for t, c in pe.most_common() if c >= 3][:2], key=cfg.num)
out['nets']['dc_commons'] = sorted([t for t, c in zero.most_common() if t not in out['nets']['pe_bars']], key=cfg.num)[:4]
out['nets']['ac_neutral_bars'] = sorted([t for t, c in neut.most_common() if t not in out['nets']['dc_commons'] and t not in out['nets']['pe_bars'] and c >= 2], key=cfg.num)[:2]
print(json.dumps(out, indent=1))
