"""List every part number the job needs datasheets for, and which are still missing.

  python bom_parts.py [--job <folder>]

Sources: each panel BOM (E3 parts list PDF or spreadsheet), each board's BOM (from its Altium .SchDoc files) and, if configured, equipment-BOM model numbers for
field devices. Compares against datasheets.csv. Parts whose designation is drawn in the graph (run graph_build
first) are MISSING when no datasheet is recorded; accessories and equipment not wired to the panel
are listed as 'accessory / not drawn' and are lower priority. Writes <work>/parts_needed.csv and prints a summary
grouped by supplier, so datasheets can be fetched vendor by vendor.
"""
import sys, os, csv, collections
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import cfg
from bom import parse_bom

SKIP = cfg.J.get('datasheet_skip_regex', r'^(SCE-|C6A-|NA-\d|W22|XW1E)')   # enclosures, patch cords, labels: no datasheet check needed
import re
have = collections.defaultdict(list)
f = cfg.job_path(cfg.J.get('datasheet_index', 'datasheets.csv'))
if os.path.exists(f):
    for r in csv.DictReader(open(f, encoding='utf-8-sig')):
        if r.get('doc_number'): have[r['part_number']].append(r['doc_number'])
need = {}
for p in cfg.PANELS:
    for r in parse_bom(cfg.job_path(cfg.panel(p)['bom'])):
        e = need.setdefault(r['pn'], dict(part_number=r['pn'], supplier=r['sup'], description=r['desc'][:80], panels=set(), designations=set(), source='panel BOM'))
        e['panels'].add(p); e['designations'].update(r['designations'])
for b in cfg.BOARDS:                     # PCB assemblies: BOM read from the Altium .SchDoc files
    import altium
    for r in altium.board_rows(cfg.board(b), cfg.job_path):
        e = need.setdefault(r['pn'], dict(part_number=r['pn'], supplier=r['sup'], description=r['desc'][:80], panels=set(), designations=set(), source='board BOM'))
        e['panels'].add(b); e['designations'].update(r['designations'])
E = cfg.J.get('equipment_bom')
if E:
    sys.argv += []
    import enrich
    for r in enrich.eqpt_rows():
        if not r.get('model'): continue
        for m in str(r['model']).split(' / '):
            m = m.strip()
            if m and m not in need:
                need[m] = dict(part_number=m, supplier=str(r.get('manufacturer') or ''), description=r['item'][:80], panels={r['system']}, designations={r['tag']}, source='equipment BOM')
drawn = set(); bdrawn = set()          # panel and board designators kept apart: F1 on a board says nothing about a panel
for b in cfg.BOARDS:
    if os.path.exists(cfg.path(f'{b}_graph.json')): bdrawn |= set(cfg.load(f'{b}_graph.json')['devices'])
for p in cfg.PANELS:
    if os.path.exists(cfg.path(f'{p}_graph.json')):
        g = cfg.load(f'{p}_graph.json'); drawn |= set(g['devices'])
        for t, d in g['devices'].items():
            for m in d.get('models') or []: drawn.add('model:' + m)
rows = []
for pn, e in sorted(need.items(), key=lambda kv: (kv[1]['supplier'], kv[0])):
    alias = cfg.J.get('pn_aliases', {}).get(pn)
    docs = have.get(pn, []) + (have.get(alias, []) if alias else [])
    if e['source'] == 'board BOM': wired = bool(e['designations'] & bdrawn) or not bdrawn
    else: wired = (e['source'] == 'panel BOM' and bool(e['designations'] & drawn)) or ('model:' + pn) in drawn or not drawn
    status = 'in library' if docs else 'skip' if re.match(SKIP, pn) else 'MISSING' if wired else 'accessory / not drawn'
    rows.append(dict(e, panels=' '.join(sorted(e['panels'])), designations=' '.join(sorted(e['designations'], key=cfg.num)[:12]), docs=' '.join(docs), status=status))
with open(cfg.path('parts_needed.csv'), 'w', newline='', encoding='utf-8') as fh:
    w = csv.DictWriter(fh, fieldnames=['part_number', 'supplier', 'description', 'panels', 'designations', 'source', 'docs', 'status']); w.writeheader(); w.writerows(rows)
c = collections.Counter(r['status'] for r in rows)
print(dict(c), '->', cfg.path('parts_needed.csv'))
by = collections.defaultdict(list)
for r in rows:
    if r['status'] == 'MISSING': by[r['supplier'] or '?'].append(r['part_number'])
for s, l in sorted(by.items()): print(f'  {s}: {", ".join(l)}')
