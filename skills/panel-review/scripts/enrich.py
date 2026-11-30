"""Stage 1b: attach datasheets, equipment-BOM rows and P&ID presence to each graph device.

  python enrich.py [--job <folder>] [panel ...]

Inputs (all optional except the graph):
  datasheets.csv   part_number, doc_number, file, status   (written by the parts stage)
  job.json equipment_bom {file, sheet, columns{system,tag,item,manufacturer,model}, header_rows}
  job.json pid {file, sheet_regex}
"""
import json, re, sys, os, csv, collections
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import cfg

FIELD_RE = re.compile(cfg.J.get('field_tag_regex', r'^[A-Z]{1,4}-\d'))

def load_docs():
    f = cfg.job_path(cfg.J.get('datasheet_index', 'datasheets.csv'))
    out = collections.defaultdict(list)
    if not os.path.exists(f): return out
    for r in csv.DictReader(open(f, encoding='utf-8-sig')):
        d = dict(file=r.get('file', ''), doc_number=r.get('doc_number') or None,
                 in_pdf_swallow=bool(r.get('doc_number')) and r.get('status', '') != 'not uploaded')
        if d not in out[r['part_number']]: out[r['part_number']].append(d)
    return out

def eqpt_rows():
    E = cfg.J.get('equipment_bom')
    if not E: return []
    import openpyxl
    wb = openpyxl.load_workbook(cfg.job_path(E['file']), data_only=True)
    ws = wb[E['sheet']] if E.get('sheet') else wb.active
    col = dict(system=0, tag=1, item=2, manufacturer=3, model=4); col.update(E.get('columns', {}))
    rows = []
    for r in ws.iter_rows(min_row=E.get('header_rows', 1) + 1, values_only=True):
        g = lambda k: r[col[k]] if col.get(k) is not None and col[k] < len(r) else None
        if not (g('tag') or g('item')): continue
        sysname = str(g('system') or '').strip().title()
        sysname = re.sub(r'(?i)-d$', '-D', sysname)
        rows.append(dict(system=sysname, tag=str(g('tag') or '').strip(), item=str(g('item') or '').strip(),
                         manufacturer=g('manufacturer') if isinstance(g('manufacturer'), str) else g('manufacturer'),
                         model=str(g('model')).replace('\n', ' / ').strip() if g('model') is not None else None))
    return rows

def pid_tags():
    Pd = cfg.J.get('pid')
    if not Pd: return {}
    import pymupdf
    d = pymupdf.open(cfg.job_path(Pd['file'])); out = {}
    rx = re.compile(Pd['sheet_regex']) if Pd.get('sheet_regex') else None
    prefixes = Pd.get('tag_prefixes', ['XV', 'PIT', 'AIT', 'LT', 'LIT', 'FIT', 'FM', 'UV', 'P', 'B', 'CF', 'DF'])
    for i, pg in enumerate(d):
        t = pg.get_text('text')
        m = rx.search(t) if rx else None
        key = m.group(0) if m else f'p{i + 1}'
        tags = set(re.findall(r'\b(?:' + '|'.join(prefixes) + r')-\d{1,3}\b', t))
        words = pg.get_text('words')
        L = [w for w in words if re.fullmatch(r'[A-Z]{2,4}', w[4]) and (w[2] - w[0]) < 30]
        N = [w for w in words if re.fullmatch(r'\d{3}', w[4])]
        for l in L:            # ISA bubbles: letters above a 3-digit loop number
            cx = (l[0] + l[2]) / 2
            for n in N:
                if 0 < n[1] - l[3] < 6 and abs((n[0] + n[2]) / 2 - cx) < 6: tags.add(f'{l[4]}-{n[4]}')
        out[key] = dict(sheet=i + 1, tags=sorted(tags))
    return out

def tag_class(t):
    m = re.match(r'^([A-Z]+)-', t); return m.group(1) if m else None

def match_eqpt(tag, systems, rows):
    mine = [r for r in rows if not systems or r['system'] in systems]
    exact = [r for r in mine if any(x.strip() == tag for x in re.split(r'[,/ ]+', r['tag']))]
    if exact: return exact, 'exact tag'
    cls = tag_class(tag)
    alias = cfg.J.get('tag_class_alias', {}).get(cls, [cls])
    cl = [r for r in mine if re.split(r'[-/ ]', r['tag'])[0] in alias]
    return cl, ('tag class ' + cls if cl else None)

def enrich(panel):
    g = cfg.load(f'{panel}_graph.json')
    docs = load_docs(); rows = eqpt_rows(); pids = pid_tags()
    P = cfg.panel(panel); aliases = cfg.J.get('pn_aliases', {})
    my_pid = {k: v for k, v in pids.items() if not P.get('pid_systems') or any(s in k for s in P['pid_systems'])}
    pid_all = set(t for v in my_pid.values() for t in v['tags'])
    systems = P.get('equipment_systems', [])
    field_devices = []
    for t, D in g['devices'].items():
        dd = []
        for pn in D.get('pn', []):
            for k in (pn, aliases.get(pn, pn)):
                for d in docs.get(k, []):
                    if d not in dd: dd.append(d)
        if D['category'] == 'field_device' or (not D['in_bom'] and FIELD_RE.match(t)):
            D['category'] = 'field_device'
            eq, how = match_eqpt(t, systems, rows)
            D['equipment_bom'] = [dict(r, match=how) for r in eq]
            models = []
            for r in eq:
                if r['model']: models += [m.strip() for m in re.split(r' / ', str(r['model']))]
            for m in models:
                for d in docs.get(m, []):
                    if d not in dd: dd.append(d)
            D['models'] = sorted(set(models))
            D['on_pid'] = (t in pid_all) if pids else None
            D['pid_sheets'] = sorted(k for k, v in my_pid.items() if t in v['tags'])
            field_devices.append(t)
        D['datasheets'] = dd
    sch_field = set(field_devices)
    pid_instr = {t for t in pid_all if FIELD_RE.match(t)}
    g['tag_reconciliation'] = dict(in_schematic_and_pid=sorted(sch_field & pid_all), schematic_only=sorted(sch_field - pid_all) if pids else [],
                                   pid_only=sorted(pid_instr - sch_field), note=cfg.J.get('pid_note', ''))
    cov = []
    for t, D in sorted(g['devices'].items()):
        pns = D.get('pn') or D.get('models') or []
        if not pns: continue
        cov.append(dict(device=t, category=D['category'], part_numbers=pns,
                        docs=[f"{d['doc_number'] or 'not uploaded'} {d['file']}" for d in D['datasheets']],
                        covered=any(d['in_pdf_swallow'] for d in D['datasheets'])))
    g['datasheet_coverage'] = cov
    g['pdf_swallow_notes'] = cfg.J.get('library_notes', {})
    cfg.dump(g, f'{panel}_graph.json')
    return g

if __name__ == '__main__':
    for p in sys.argv[1:] or cfg.PANELS:
        g = enrich(p)
        r = g['tag_reconciliation']
        print(p, 'on P&ID and schematic:', len(r['in_schematic_and_pid']), '| schematic only:', r['schematic_only'], '| P&ID only:', r['pid_only'])
        unc = [c for c in g['datasheet_coverage'] if not c['covered']]
        print('  devices with part numbers', len(g['datasheet_coverage']), '| without a library datasheet', len(unc), sorted(set(pn for c in unc for pn in c['part_numbers'])))
