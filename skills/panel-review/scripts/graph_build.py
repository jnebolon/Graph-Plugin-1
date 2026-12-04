"""Stage 1: extract every panel schematic into a graph.

  python graph_build.py [--job <folder>] [panel ...]

Reads job.json, extracts each sheet (extract.py), parses the panel BOM (bom.py), builds the
physical-net graph (build.py), reads breaker ratings drawn next to each CB tag, and prints a
self-check summary. Outputs in the work folder: <panel>_pages.json, <panel>_graph.json,
<panel>_cb_ratings.json.
"""
import sys, os, re, json, math, collections
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import cfg
if __name__ == '__main__' and not sys.argv[1:]: cfg.skip_without_panels('graph_build.py')
pymupdf = cfg.require('pymupdf')
from extract import extract_page
from bom import parse_bom
import build as B

B.EXTRA_CATEGORY = [tuple(x) for x in cfg.J.get('categories', [])]

def titles(doc, pages, rect):
    if not rect: return {p: '' for p in pages}
    return {p: doc[p - 1].get_text('text', clip=pymupdf.Rect(*rect)).split('\n')[0].strip() for p in pages}

def drawn_ratings(doc, pages, tag_re=r'CB\d+', amp_re=r'\d+(\.\d+)?A', max_dist=40):
    """Breaker rating text ('4A', '15A') nearest each breaker tag on the sheet."""
    got = {}
    for p in pages:
        ws = doc[p - 1].get_text('words')
        tags = [w for w in ws if re.fullmatch(tag_re, w[4])]
        amps = [w for w in ws if re.fullmatch(amp_re, w[4])]
        for t in tags:
            c = ((t[0] + t[2]) / 2, (t[1] + t[3]) / 2)
            best = min(amps, key=lambda a: math.hypot((a[0] + a[2]) / 2 - c[0], (a[1] + a[3]) / 2 - c[1]), default=None)
            if not best: continue
            d = math.hypot((best[0] + best[2]) / 2 - c[0], (best[1] + best[3]) / 2 - c[1])
            if d < max_dist: got.setdefault(t[4], float(best[4][:-1]))
    return got

def run(panel):
    P = cfg.panel(panel)
    sch = cfg.job_path(P['schematic']); bomf = cfg.job_path(P['bom'])
    doc = pymupdf.open(sch)
    pages = P.get('pages') or list(range(1, len(doc) + 1))
    if isinstance(pages, int): pages = list(range(1, pages + 1))
    bom = parse_bom(bomf)
    if not bom:
        sys.exit(f'{panel}: no rows parsed from {bomf}. parse_bom reads an E3 parts-list PDF, or a .xlsx/.xlsm/.csv BOM whose header it recognises; '
                 'for other headers set bom_columns for this panel in job.json (references/job-config.md, "BOM formats").')
    known = set(d for r in bom for d in r['designations'] if d and not d.isdigit())
    pns = set(r['pn'] for r in bom)
    res = [extract_page(doc[p - 1], p - 1, known, pns) for p in pages]
    cfg.dump(res, f'{panel}_pages.json')
    g = B.build(panel, res, bom, titles(doc, pages, cfg.J.get('title_rect')))
    g['source'] = dict(schematic=os.path.basename(sch), bom=os.path.basename(bomf), revision=P.get('revision', ''),
                       drawing=cfg.J.get('drawing', ''))
    cfg.dump(g, f'{panel}_graph.json')
    cfg.dump(drawn_ratings(doc, pages, cfg.J.get('breaker_tag_regex', r'CB\d+')), f'{panel}_cb_ratings.json')
    # ---- self-check summary --------------------------------------------------------------
    c = collections.Counter(i['type'] for i in g['issues'])
    xr = g['checks'].get('xref_label', [])
    unl = sum(r['n_unlabeled'] for r in res)
    summary = dict(panel=panel, sheets=len(pages), devices=len(g['devices']), wires=len(g['wires']), nets=len(g['nets']),
                   jumpers=len(g['jumpers']), cables=len(g['cables']), issues=dict(c),
                   xref_ok=f"{sum(1 for x in xr if x['ok'])}/{len(xr)}", unlabelled_edges=unl,
                   bom_not_drawn=g['bom_designations_not_drawn'],
                   drawn_not_in_bom=sorted(t for t, d in g['devices'].items() if not d['in_bom']),
                   signal_name_collisions=len(g['checks'].get('signal_name_collision', [])),
                   multi_breaker_nets=len(g['checks'].get('net_fed_by_multiple_breakers', [])))
    cfg.dump(summary, f'{panel}_selfcheck.json')
    return summary

if __name__ == '__main__':
    for p in sys.argv[1:] or cfg.PANELS:
        s = run(p)
        print(json.dumps(s, indent=1))
