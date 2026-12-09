"""Folder intake: classify every file in a job folder and propose panels and boards.

    python intake.py --folder <dir>                 survey: writes <dir>/_panel-review/work/intake.json
    python intake.py --write-job <dir> [--replace]  write job.json from the groups marked "confirmed": true
    python intake.py --split <dir> [--dest <parent>] copy each confirmed group into its own bundle folder

The survey walks <dir> recursively (skipping _panel-review/), records every file's path, size, kind
and reader (the script that will read it, or "none yet: <reason>"), and proposes groups:

  boards  Altium .SchDoc sheets, grouped by these signals, strongest first:
            1. a .PrjPcb's document list ([DocumentN] DocumentPath=);
            2. the sheet hierarchy (a top sheet plus every sheet its sheet symbols reach);
            3. a .NET netlist, attached by its ProjectName header, else by designator overlap;
               a netlist that covers sheets no hierarchy joins proposes a flat board;
            4. a BOM, attached by designator overlap, with its P/N: / Revision: header row as support.
          Every board is checked for designators repeated across its sheets: a clash marks the group
          "conflict" and lists the designators; nothing is merged silently.
  panels  a possible E3 schematic PDF paired with a BOM by shared drawing number or file-name stem.
          No pair is guessed: an ambiguous or missing match leaves the files unplaced.

Each group has a suggested name, its kind, members with roles, evidence strings and
"confirmed": false. Files that could belong to a group but fit none are listed in "unplaced" with a
reason. The survey never writes job.json and never builds a graph; it writes only intake.json.

--write-job reads intake.json and adds a job.json entry for every confirmed group: "boards" entries
(see "Boards" in references/job-config.md) and "panels" entries, with paths relative to the job
folder. It refuses when nothing is confirmed, when a confirmed board's sheets repeat a designator,
and when an entry of the same name exists, unless --replace is given. It warns (and still writes) when a
new entry reads the same schematic or sheets as an entry already in job.json under another name.

--split is for a folder holding more than one board, or boards beside panels. Every board and panel writes
its results to <folder>/board-graph/, so they would share one builds.json (and panel and PCB builds cannot
share one); several panels alone are a normal panel job and need no split. --split copies each confirmed group's member files into <dest>/<name>/ (boards under files/), default
<dir>/_bundles/, and writes that folder's intake.json (the one group, confirmed) and job.json, so each is a
bundle of its own. The original files are only read. It refuses when a target folder already exists.
"""
import collections, datetime, json, os, re, sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

if hasattr(sys.stdout, 'reconfigure'):
    sys.stdout.reconfigure(errors='replace'); sys.stderr.reconfigure(errors='replace')

WORK = os.path.join('_panel-review', 'work')
SKIP_DIRS = {'_panel-review', 'board-graph', '_board-viewer', '_bundles'}   # plugin outputs and --split copies
# <job>/specs/ holds datasheets panel-parts downloaded; skipped only when it has panel-parts' manifest.csv
SCHEMA = 'panel-review-intake/1'

ALTIUM_UNREAD = {
    '.pcbdoc': 'Altium PCB layout', '.schlib': 'Altium schematic library', '.pcblib': 'Altium PCB library',
    '.outjob': 'Altium output job', '.pcbdwf': 'Altium draftsman drawing', '.intlib': 'Altium integrated library',
    '.prjpcbstructure': 'Altium project structure', '.harness': 'Altium harness definition',
    '.schdocpreview': 'Altium preview', '.pcbdocpreview': 'Altium preview',
}
VISIO = {'.vsd', '.vsdx', '.vsdm', '.vss', '.vssx', '.vst', '.vstx'}
AUTOCAD = {'.dwg', '.dxf'}
IMAGES = {'.png', '.jpg', '.jpeg', '.tif', '.tiff', '.bmp', '.gif', '.heic', '.webp'}
TABULAR = {'.xlsx', '.xlsm', '.csv'}
OLD_SPREADSHEET = {'.xls', '.ods'}
PLUGIN_FILES = {'job.json', 'parts.json', 'datasheets.csv', 'findings_manual.json'}

# overlap thresholds for attaching a netlist or BOM to a board (Jaccard of designator sets)
ATTACH_MIN = 0.6          # best match must reach this
ATTACH_MARGIN = 0.2       # and beat the runner-up by this much
COVER_MIN = 0.9           # a sheet "belongs to" a netlist/BOM when this share of its designators is in it



def usable_name(name):
    """name with every run of other characters (spaces, brackets) turned into one _, for the refusal hint."""
    return re.sub(r'[^A-Za-z0-9_.-]+', '_', str(name or '')).strip('_.-') or 'board'

def _natural(s):
    return [int(t) if t.isdigit() else t for t in re.split(r'(\d+)', s)]


def _rel(folder, p):
    return os.path.relpath(p, folder).replace('\\', '/')


def _base(p):
    return os.path.basename(p.replace('\\', '/'))


def _short(names, n=12):
    names = sorted(names, key=_natural)
    return ', '.join(names[:n]) + (f' ... (+{len(names) - n} more)' if len(names) > n else '')


# ---------------- per-file readers (cheap checks) ------------------------------------------------------

def read_schdoc(path):
    """Designators (per part, for multi-part components), child sheet file names, port count and the
    document parameters of one .SchDoc."""
    from altium import records
    R = records(path)
    byidx = {i - 1: r for i, r in enumerate(R)}
    des = {r.get('OWNERINDEX'): (r.get('TEXT') or '').strip() for r in R if r.get('RECORD') == '34'}
    parts = []
    for i, r in byidx.items():
        if r.get('RECORD') != '1': continue
        kind = r.get('COMPONENTKINDVERSION2') or r.get('COMPONENTKIND') or '0'
        ref = des.get(str(i), '').lstrip('!')
        if not ref or kind == '2': continue                  # graphical components are drawings
        multi = int(r.get('PARTCOUNT', '1') or 1) > 2          # PARTCOUNT is the part count plus one
        parts.append((ref, r.get('CURRENTPARTID', '1') if multi else ''))
    children = [r.get('TEXT') for r in R if r.get('RECORD') == '33' and r.get('TEXT')]
    params = {}
    for r in R:
        if r.get('RECORD') == '41' and r.get('OWNERINDEX') in (None, '', '0', '-1'):
            v = (r.get('TEXT') or '').strip()
            if r.get('NAME') and v and v != '*' and not v.startswith('<'):
                params.setdefault(r['NAME'], v)
    keep = {k: params[k] for k in params if re.search(r'number|rev|title|project|prj', k, re.I)
            and not re.search(r'sheet|document|versioncontrol', k, re.I)}
    return dict(parts=sorted(set(parts)), children=children,
                ports=sum(1 for r in R if r.get('RECORD') == '18'), params=keep)


def read_prjpcb(path):
    """DocumentPath values of the [DocumentN] sections (not generated or output documents)."""
    docs, sec = [], ''
    for line in open(path, encoding='latin-1'):
        m = re.match(r'\s*\[(.+)\]\s*$', line)
        if m: sec = m.group(1); continue
        m = re.match(r'\s*DocumentPath=(.+?)\s*$', line)
        if m and re.fullmatch(r'Document\d+', sec): docs.append(m.group(1))
    return docs


def read_net(path):
    """(designators, project name or '', format) of a netlist; designators empty if unrecognised."""
    from altium import read_netlist
    text = open(path, encoding='latin-1').read()
    nets = read_netlist(path)
    refs = {p.rsplit(':', 1)[0] for v in nets.values() for p in v}
    refs |= {m.group(1) for m in re.finditer(r'(?m)^\s*\{I\s+.*\s(\S+)\s*$', text)}          # Protel {I fp REF
    refs |= set(re.findall(r'\(compInst\s+"([^"]+)"', text))                                   # ACCEL
    refs = {r.lstrip('!') for r in refs if r}
    proj = ''
    m = re.search(r'"ProjectName"\s+"([^"]*)"', text) or re.match(r'\s*ACCEL_ASCII\s+"([^"]*\.PrjPcb)"', text, re.I)
    if m: proj = m.group(1)
    fmt = 'ACCEL ASCII' if text.lstrip().startswith('ACCEL_ASCII') else 'Protel' if '{COMPONENT' in text or re.search(r'(?m)^\s*\[\s*$', text) else ''
    return (refs if nets else set()), proj, fmt, len(nets)


def bom_header(path):
    """The P/N: and Revision: values from the rows above a spreadsheet BOM's header, if any."""
    from bom import _sheets, _find_header
    for _, rows in _sheets(path, None):
        h = _find_header(rows, None, None)
        if not h: continue
        got = {}
        for row in rows[:h[0]]:
            for i, c in enumerate(row):
                k = re.sub(r'[\s:.]+$', '', c).lower()
                if k in ('p/n', 'pn', 'part number', 'revision', 'rev') and i + 1 < len(row):
                    v = next((x for x in row[i + 1:] if x), '')
                    if v: got['revision' if k.startswith('rev') else 'pn'] = v
        return got
    return {}


def read_pdf(path):
    """kind, reader, extra fields for one PDF."""
    try:
        import pymupdf
    except ImportError:
        return 'PDF', 'none yet: pymupdf is not installed, so the PDF was not opened', dict(confidence='low')
    try:
        d = pymupdf.open(path)
    except Exception as e:
        return 'PDF (unreadable)', f'none yet: could not open ({type(e).__name__})', {}
    with d:
        meta = d.metadata or {}
        made = ' '.join(x for x in (meta.get('creator'), meta.get('producer')) if x)
        n = len(d)
        texts = [d[i].get_text() for i in range(min(2, n))]
        extra = dict(pages=n)
        if made: extra['made_by'] = made
        if not any(t.strip() for t in texts):
            return ('image-only PDF (possible scan or hand-drawn sheet)',
                    'none yet: no reader for scanned or hand-drawn drawings', extra)
        words = {w[4] for w in d[0].get_text('words')}
        if {'Pos.', 'Amount', 'Ident-No.'} <= words:
            from bom import parse_bom
            try: rows = parse_bom(path)
            except Exception: rows = []
            if rows:
                extra['bom_rows'] = len(rows)
                extra['designators'] = sorted({x for r in rows for x in r['designations']}, key=_natural)
                return 'E3 parts-list PDF', 'bom.py (parse_bom)', extra
        name = _base(path).lower()
        if re.search(r'altium', made, re.I):
            extra['note'] = 'a PDF print from Altium Designer; the .SchDoc files are what the plugin reads'
            if re.search(r'markup|redline|marked|comment', name): extra['note'] += '; the name suggests a markup'
            return 'other PDF', 'none: reference document', extra
        # E3 schematic heuristic: the conventions the extractor relies on (references/e3-conventions.md)
        saw = []
        if re.search(r'\bE3\b|E3\.series|zuken', made, re.I): saw.append(f'made by "{made}"')
        p = d[0]
        if p.rect.width > p.rect.height: saw.append('landscape page 1')
        try:
            dr = p.get_drawings()
        except Exception:
            dr = []
        blue = sum(1 for g in dr if g.get('color') and tuple(round(c, 2) for c in g['color'][:3]) == (0.0, 0.0, 1.0))
        circ = sum(1 for g in dr if 8 <= g['rect'].width <= 10 and 8 <= g['rect'].height <= 10)
        if blue >= 20: saw.append(f'{blue} blue strokes on page 1 (wire colour)')
        if circ >= 5: saw.append(f'{circ} 9x9 shapes on page 1 (terminal circles)')
        strong = bool(re.search(r'\bE3\b|E3\.series|zuken', made, re.I)) or (blue >= 20 and circ >= 5)
        if strong and n >= 2:
            extra.update(confidence='low', saw=saw + [f'{n} pages'])
            stem_words = set(re.findall(r'[A-Za-z0-9][A-Za-z0-9\-]{3,}', ' '.join(texts)))
            extra['tokens'] = sorted(t for t in stem_words if re.search(r'\d', t) and re.search(r'[-]', t))[:40]
            return 'possible E3 schematic PDF', 'graph_build.py, once Claude confirms it on a rendered page', extra
        if re.search(r'markup|redline|marked|comment|rfi|as-?built', name): extra['note'] = 'the name suggests a markup'
        elif n >= 3 and p.rect.width < p.rect.height: extra['note'] = 'portrait, several pages: probably a datasheet or manual'
        return 'other PDF', 'none: reference document', extra


def classify(folder, path):
    """One intake.json file record."""
    ext = os.path.splitext(path)[1].lower()
    name = _base(path).lower()
    e = dict(path=_rel(folder, path), size=None)
    try:
        e['size'] = os.path.getsize(path)
        if ext == '.schdoc':
            info = read_schdoc(path)
            e.update(kind='Altium schematic sheet', reader='altium.py (as a board sheet)',
                     designators=len({r for r, _ in info['parts']}), child_sheets=info['children'],
                     ports=info['ports'])
            if info['params']: e['sheet_parameters'] = info['params']
            e['_info'] = info
        elif ext == '.prjpcb':
            docs = read_prjpcb(path)
            e.update(kind='Altium project', reader='intake.py (its document list groups the sheets)', documents=docs)
        elif ext == '.net':
            refs, proj, fmt, nn = read_net(path)
            if refs:
                e.update(kind='Altium netlist', reader='altium.py (netlist cross-check)', format=fmt, nets=nn,
                         designators=len(refs))
                if proj: e['project_name'] = proj
                e['_refs'] = refs
            else:
                e.update(kind='netlist (format not recognised)',
                         reader='none yet: altium.py reads ACCEL ASCII and Protel netlists only')
        elif ext in ALTIUM_UNREAD:
            e.update(kind=ALTIUM_UNREAD[ext], reader=f'none yet: no reader for {ext} files')
        elif name in PLUGIN_FILES:
            e.update(kind='panel-review job file', reader='the plugin scripts (configuration)')
        elif ext in TABULAR:
            from bom import parse_bom
            try:
                rows = parse_bom(path, columns={}, sheet=None, header_row=None)
            except Exception as x:
                rows = []; e['note'] = f'could not read: {type(x).__name__}'
            if rows:
                refs = {d for r in rows for d in r['designations']}
                e.update(kind='BOM', reader='bom.py (parse_bom)', bom_rows=len(rows), designators=len(refs), _refs=refs)
                if ext != '.csv':
                    try: h = bom_header(path)
                    except Exception: h = {}
                    if h: e['bom_header'] = h
            else:
                e.update(kind='CSV (not a BOM)' if ext == '.csv' else 'spreadsheet (not a BOM)',
                         reader='none: no BOM header row found (a part-number column plus quantity or designators)')
        elif ext in OLD_SPREADSHEET:
            e.update(kind='spreadsheet (not read)', reader=f'none yet: parse_bom does not read {ext}; save it as .xlsx')
        elif ext == '.pdf':
            kind, reader, extra = read_pdf(path)
            e.update(kind=kind, reader=reader, **{k: v for k, v in extra.items() if k not in ('designators', 'tokens')})
            if 'designators' in extra: e['_refs'] = set(extra['designators']); e['designators'] = len(extra['designators'])
            if 'tokens' in extra: e['_tokens'] = extra['tokens']
        elif ext in VISIO:
            e.update(kind='Visio drawing', reader='none yet: no Visio reader')
        elif ext in AUTOCAD:
            e.update(kind='AutoCAD drawing', reader=f'none yet: no AutoCAD reader for {ext}')
        elif ext in IMAGES:
            e.update(kind='image (possible scan or hand-drawn sheet)', reader='none yet: no reader for scanned or hand-drawn drawings')
        else:
            e.update(kind='other', reader='none')
    except Exception as x:
        e.update(kind=e.get('kind', 'unreadable'), reader=f'none yet: could not read ({type(x).__name__}: {x})'[:200])
    return e


# ---------------- grouping ------------------------------------------------------------------------------

def _channel_parts(sheets, info):
    """[(sheet, designator, part)] for a group of sheets. A sheet placed by two or more sheet symbols of the
    group is a multichannel sheet: its parts are listed once per channel with Altium's default channel
    designator (C1 -> C1A, C1B ...), as pcb_graph.py reads them."""
    from altium import channel_ref
    placed = collections.Counter(os.path.basename(c.replace('\\', '/')).lower() for s in sheets for c in info[s]['children'])
    out = []
    for s in sheets:
        k = placed.get(os.path.basename(s).lower(), 0)
        for ch in ([None] if k < 2 else [(i, '') for i in range(k)]):
            out += [(s, channel_ref(ref, ch), part) for ref, part in info[s]['parts']]
    return out


def _clashes(sheets, info):
    """{designator: [sheets]} for designators that appear on more than one sheet of a group.
    A multi-part component's parts (U1 part A, U1 part B) may sit on different sheets; the same part twice may not.
    Multichannel sheets count once per channel (_channel_parts)."""
    seen = collections.defaultdict(list)               # ref -> [(sheet, part)]
    for s, ref, part in _channel_parts(sheets, info):
        if '?' in ref: continue                            # not annotated yet
        seen[ref].append((s, part))
    out = {}
    for ref, occ in seen.items():
        ss = {s for s, _ in occ}
        if len(ss) < 2: continue
        parts = [p for _, p in occ]
        # allowed only when every occurrence is a part of a multi-part component, each part on one sheet
        if '' in parts or len(set(parts)) != len(parts): out[ref] = ss
    return {r: sorted(_base(x) for x in ss) for r, ss in sorted(out.items(), key=lambda kv: _natural(kv[0]))}


def _jaccard(a, b):
    return len(a & b) / len(a | b) if a or b else 0.0


def _number_token(*texts):
    for t in texts:
        if not t: continue
        m = re.search(r'(?<![A-Za-z0-9])([A-Za-z]{0,3}\d+(?:-\d+)*)', t)
        if m and re.search(r'\d{3,}', m.group(1)): return m.group(1)
    return ''


def _slug(s):
    return re.sub(r'[^a-z0-9]+', '-', s.lower()).strip('-')[:32] or 'board'


def _board_pdf(g, num, files, taken):
    """The board's schematic PDF print: the one 'other PDF' (not an E3 schematic, not a markup) in the
    folder of the board's sheets whose name holds the board number, or its first two hyphen segments
    (A04-00500 of A04-00500-01). None when there is no such PDF or more than one."""
    if not num: return None
    dirs = {os.path.dirname(s) for s in g['sheets']}
    root = '-'.join(num.lower().split('-')[:2])
    hits = []
    for f in files:
        if f['kind'] not in ('other PDF', 'PDF') or f['path'] in taken or os.path.dirname(f['path']) not in dirs: continue
        name = _base(f['path']).lower()
        if 'markup' in str(f.get('note', '')) or re.search(r'markup|redline|marked|comment', name): continue
        why = num if num.lower() in name else (root if len(root) >= 5 and root in name else '')
        if why: hits.append(dict(f, _why=why))
    return hits[0] if len(hits) == 1 else None


def propose(folder, files):
    """groups, unplaced"""
    by_path = {f['path']: f for f in files}
    sheets = [f['path'] for f in files if f['kind'] == 'Altium schematic sheet']
    info = {p: by_path[p]['_info'] for p in sheets}
    groups, unplaced = [], []
    placed = set()

    def sheet_lookup(name, near):
        """The sheet a child or project link names, relative to the folder of `near` (an absolute link: its file
        name in that folder). Never a same-named sheet elsewhere: that may belong to another board."""
        want = name.replace('\\', '/')
        if re.match(r'([A-Za-z]:)?/', want): want = _base(want)
        cand = os.path.normpath(os.path.join(os.path.dirname(near), want)).replace('\\', '/').lower()
        return next((p for p in sheets if p.lower() == cand), None)

    def board(members, evidence, project=None):
        g = dict(kind='board', sheets=sorted(members, key=_natural), evidence=evidence, project=project,
                 netlist=None, bom=None, extra=[])
        groups.append(g); placed.update(members)
        return g

    # 1. projects ----------------------------------------------------------------------------------
    claimed = collections.defaultdict(list)
    for f in files:
        if f['kind'] != 'Altium project': continue
        found, missing, other = [], [], []
        for d in f['documents']:
            if d.lower().endswith('.schdoc'):
                s = sheet_lookup(d, f['path'])
                (found if s else missing).append(s or d)
            else:
                tgt = os.path.normpath(os.path.join(os.path.dirname(f['path']), d.replace('\\', '/'))).replace('\\', '/')
                if tgt in by_path: other.append(tgt)
        for s in found: claimed[s].append(f['path'])
        f['_found'], f['_missing'], f['_other'] = found, missing, other
    for f in files:
        if f['kind'] != 'Altium project': continue
        mine = [s for s in f['_found'] if len(claimed[s]) == 1]
        for s in f['_found']:
            if len(claimed[s]) > 1 and s not in placed:
                unplaced.append(dict(path=s, reason='listed by more than one project: ' + ', '.join(_base(p) for p in claimed[s])))
                placed.add(s)
        if not mine:
            unplaced.append(dict(path=f['path'], reason='the project lists no .SchDoc found in this folder'))
            continue
        ev = [f'{_base(f["path"])} lists {len(f["documents"])} documents; {len(mine)} of its .SchDoc sheets are in the folder']
        if f['_missing']: ev.append('listed but not found: ' + ', '.join(_base(m) for m in f['_missing']))
        g = board(mine, ev, project=f['path'])
        g['extra'] = [(o, 'project document (not read)') for o in f['_other']]
        reach = {c for s in mine for c in (sheet_lookup(n, s) for n in info[s]['children']) if c}
        outside = sorted(reach - set(mine))
        if outside: ev.append('sheet symbols also name sheets the project does not list: ' + ', '.join(_base(x) for x in outside))
        tops = [s for s in mine if not any(sheet_lookup(n, p) == s for p in mine for n in info[p]['children'])]
        if tops: ev.append('hierarchy agrees: top sheet ' + ', '.join(_base(t) for t in tops)
                           + f' reaches {len(reach & set(mine))} of the other sheets')

    # 2. hierarchy ---------------------------------------------------------------------------------
    rest = [s for s in sheets if s not in placed]
    kids, broken = {}, collections.defaultdict(list)
    for s in rest:
        kids[s] = []
        for n in info[s]['children']:
            c = sheet_lookup(n, s)
            if c: kids[s].append(c)
            else: broken[s].append(n)
    parents = collections.defaultdict(set)
    for s, cs in kids.items():
        for c in cs: parents[c].add(s)
    tops = [s for s in rest if not parents[s]]

    def reach(t):
        out, todo = [t], [t]
        while todo:
            for c in kids.get(todo.pop(), []):
                if c not in out and c in kids: out.append(c); todo.append(c)
        return out
    reached = {t: reach(t) for t in tops if kids[t] or broken[t]}
    owners = collections.defaultdict(list)
    for t, ss in reached.items():
        for s in ss: owners[s].append(t)
    for s, ts in owners.items():
        if len(ts) > 1:
            unplaced.append(dict(path=s, reason='reachable from more than one top sheet: ' + ', '.join(_base(t) for t in ts)
                                 + '; a sheet shared by two boards, or two revisions of one board'))
            placed.add(s)
    for t, ss in reached.items():
        mine = [s for s in ss if len(owners[s]) == 1]
        ev = [f'sheet hierarchy: top sheet {_base(t)} reaches ' + (', '.join(_base(s) for s in mine if s != t) or 'no sheet in the folder')]
        g = board(mine, ev)
        g['top'] = t
        for p in mine:
            for n in broken[p]:
                ev.append(f'broken link: {_base(p)} names child sheet "{n}", which is not in its folder')
    for p, ns in broken.items():
        for n in ns:
            unplaced.append(dict(missing=n, reason=f'child sheet named by {p} is not in its folder (renamed, moved or never copied)'))
    reached_any = {s for ss in reached.values() for s in ss}
    for s in rest:                     # sheets that name each other in a loop: no top sheet reaches them
        if s not in placed and s not in reached_any and parents[s]:
            unplaced.append(dict(path=s, reason='its sheet links form a loop with no top sheet (named by '
                                 + ', '.join(sorted(_base(p) for p in parents[s])) + ')'))
            placed.add(s)
    singles = [s for s in rest if s not in placed]
    all_broken = [n for ns in broken.values() for n in ns]
    netfiles = [f for f in files if f['kind'] == 'Altium netlist']

    def covered(s, refs):
        p = {r for r, _ in info[s]['parts']}
        return bool(p) and len(p & refs) / len(p) >= COVER_MIN
    for s in list(singles):            # boards share designators (C1, R1 ...), so containment alone can't decide
        hits = [f['path'] for f in netfiles if covered(s, f['_refs'])]
        if len(hits) > 1:
            singles.remove(s); placed.add(s)
            unplaced.append(dict(path=s, reason='no sheet names it as a child, and its designators appear in more than one netlist ('
                                 + ', '.join(_base(h) for h in hits) + '): cannot tell which board it belongs to'))

    # 3. netlists: by project name, by overlap with a board, or as the seed of a flat board ---------------
    def gref(g):
        return {r for _, r, _ in _channel_parts(g['sheets'], info)}

    def attach(kind, f, refs, ev_head):
        """Attach a netlist or BOM to the best-matching board by designator overlap; True if attached."""
        scores = sorted(((_jaccard(refs, gref(g)), i) for i, g in enumerate(groups) if g['kind'] == 'board'), reverse=True)
        best = scores[0] if scores else (0.0, None)
        second = scores[1][0] if len(scores) > 1 else 0.0
        if best[1] is not None and best[0] >= ATTACH_MIN and best[0] - second >= ATTACH_MARGIN:
            g = groups[best[1]]
            if g[kind]:                                   # two netlists or BOMs for one board: the user picks
                f['_taken'] = f'best match is the board of {_base(g["sheets"][0])} (overlap {best[0]:.2f}), which already has {_base(g[kind])}'
                return scores
            g[kind] = f['path']
            g['evidence'].append(f'{ev_head}{_base(f["path"])} shares {len(refs & gref(g))} designators with these sheets '
                                 f'(overlap {best[0]:.2f}; next best {second:.2f})')
            return True
        return scores

    for f in [f for f in files if f['kind'] == 'Altium netlist']:
        refs = f['_refs']
        proj = (f.get('project_name') or '').lower()
        hit = [g for g in groups if g['project'] and proj and _base(g['project']).lower() == _base(proj)]
        if len(hit) == 1 and not hit[0]['netlist']:
            j = _jaccard(refs, gref(hit[0]))
            hit[0]['netlist'] = f['path']
            hit[0]['evidence'].append(f'{_base(f["path"])} header names the project {f["project_name"]} (designator overlap {j:.2f})'
                                      + ('' if j >= ATTACH_MIN else f'; LOW OVERLAP (below {ATTACH_MIN}): the netlist may be out of date'))
            continue
        head = (f'netlist header names {f["project_name"]}, which is not in the folder; ' if proj else 'netlist has no project name; ')
        got = attach('netlist', f, refs, head)
        if got is True:
            # sheets no hierarchy joined but whose parts are all in this netlist: possibly a renamed child
            g = next(g for g in groups if g['netlist'] == f['path'])
            for s in list(singles):
                if covered(s, refs):
                    singles.remove(s); placed.add(s)
                    unplaced.append(dict(path=s, reason=f'its designators are in {_base(f["path"])} (board of {_base(g["sheets"][0])}), '
                                         'but no sheet of that board names it: a child sheet whose parent link is broken or renamed?'))
            continue
        cover = [s for s in singles if covered(s, refs)]
        if cover:
            j = _jaccard(refs, {r for s in cover for r, _ in info[s]['parts']})
            ev = [f'flat design (no sheet symbols): {_base(f["path"])} holds at least {int(COVER_MIN * 100)}% of the designators of '
                  + ', '.join(_base(s) for s in cover) + f'; overlap of the whole set {j:.2f}']
            if proj: ev.append(f'netlist header names the project {f["project_name"]}, which is not in the folder')
            for s in cover: singles.remove(s)
            g = board(cover, ev); g['netlist'] = f['path']
            continue
        if f.get('_taken'):
            unplaced.append(dict(path=f['path'], reason='netlist not attached: ' + f['_taken'])); continue
        unplaced.append(dict(path=f['path'], reason='matched no board: designator overlap '
                             + (', '.join(f'{s:.2f}' for s, _ in got[:3]) if got else 'with no board') + ' (needs >= '
                             + f'{ATTACH_MIN} and a lead of {ATTACH_MARGIN})'))

    # 4. leftover sheets: flat boards with no netlist ------------------------------------------------------
    by_dir = collections.defaultdict(list)
    for s in singles: by_dir[os.path.dirname(s)].append(s)
    for d, ss in by_dir.items():
        others = sorted({_base(g['sheets'][0]) for g in groups if any(os.path.dirname(s) == d for s in g['sheets'])})
        if others:                     # the folder already holds a board: don't invent a second one from leftovers
            for s in ss:
                unplaced.append(dict(path=s, reason='no sheet names it as a child and no netlist places it; this folder already holds '
                                     'the board(s) of ' + ', '.join(others) + ', so it is not grouped by folder'))
                placed.add(s)
            continue
        if len(ss) == 1 and info[ss[0]]['ports']:
            s = ss[0]
            why = (f'no sheet names it as a child and it has {info[s]["ports"]} ports, so it may be a child sheet whose parent is missing')
            if all_broken: why += '; sheets in the job folder name missing children: ' + ', '.join(sorted(set(all_broken)))
            unplaced.append(dict(path=s, reason=why)); placed.add(s); continue
        ev = ['no project, no sheet symbols and no netlist joins these sheets; proposed together only because they share the folder '
              + (repr(d) if d else '(job folder root)') + ': confirm with the user']
        board(ss, ev)

    # 5. BOMs: attach to boards by designator overlap --------------------------------------------------
    boms = [f for f in files if f['kind'] in ('BOM', 'E3 parts-list PDF')]
    left_boms = []
    for f in boms:
        if f['kind'] != 'BOM' or not any(g['kind'] == 'board' for g in groups):
            left_boms.append(f); continue
        h = f.get('bom_header', {})
        head = ('BOM header ' + ', '.join(f'{"P/N" if k == "pn" else "Revision"}: {v}' for k, v in h.items()) + '; ') if h else 'BOM (no P/N header); '
        got = attach('bom', f, f['_refs'], head)
        if got is True:
            g = next(g for g in groups if g['bom'] == f['path'])
            num = _number_token(h.get('pn', ''))
            if num:
                where = [x for x in g['sheets'] + [g['project'], g['netlist']] if x and num.lower() in _base(x).lower()]
                where += [s for s in g['sheets'] if any(num.lower() in str(v).lower() for v in info[s]['params'].values())]
                if where: g['evidence'].append(f'P/N {num} also appears in ' + ', '.join(sorted({_base(w) for w in where})))
            if h.get('revision'): g['revision'] = h['revision']
        else:
            left_boms.append(f); f['_bom_scores'] = got

    # 6. clash check, names ----------------------------------------------------------------------------
    used = set()
    placed_pdfs = set()
    out = []
    for g in groups:
        if g['kind'] != 'board': continue
        cl = _clashes(g['sheets'], info)
        num = ''
        for src in (g['project'], g['netlist'], g['bom']):
            if src:
                num = _number_token(_base(src))
                if num: break
        if not num and g['bom']: num = _number_token(by_path[g['bom']].get('bom_header', {}).get('pn', ''))
        if not num:
            for s in g['sheets']:
                num = _number_token(*info[s]['params'].values())
                if num: break
        name = _slug(num or os.path.splitext(_base(g.get('top') or g['sheets'][0]))[0])
        n, k = name, 2
        while n in used: n = f'{name}-{k}'; k += 1
        used.add(n)
        members = [dict(path=s, role='schematic sheet') for s in g['sheets']]
        if g['project']: members.insert(0, dict(path=g['project'], role='project'))
        if g['netlist']: members.append(dict(path=g['netlist'], role='netlist'))
        if g['bom']: members.append(dict(path=g['bom'], role='bom'))
        members += [dict(path=p, role=r) for p, r in g['extra']]
        pdf = _board_pdf(g, num, files, placed_pdfs)
        if pdf:
            members.append(dict(path=pdf['path'], role='schematic pdf')); placed_pdfs.add(pdf['path'])
            g['evidence'].append(f'schematic PDF {_base(pdf["path"])}: same folder as the sheets, shares number {pdf["_why"]}'
                                 + (' (printed from Altium)' if 'altium' in str(pdf.get('made_by', '')).lower() else ''))
        rev = g.get('revision') or next((v for s in g['sheets'] for k2, v in info[s]['params'].items() if re.search(r'rev', k2, re.I)), '')
        e = dict(name=n, kind='board', status='conflict' if cl else 'ok', confirmed=False, members=members,
                 evidence=g['evidence'], revision=rev)
        if cl:
            e['clashes'] = cl
            e['evidence'].append(f'CONFLICT: {len(cl)} designators appear on more than one sheet: {_short(cl)}; '
                                 'these sheets are probably from more than one board')
        out.append(e)
    # look-alike trees: two boards with the same sheet names (two revisions of one board?)
    sig = collections.defaultdict(list)
    for e in out:
        sig[frozenset(_base(m['path']).lower() for m in e['members'] if m['role'] == 'schematic sheet')].append(e['name'])
    for e in out:
        same = [x for x in sig[frozenset(_base(m['path']).lower() for m in e['members'] if m['role'] == 'schematic sheet')] if x != e['name']]
        if same: e['evidence'].append('same sheet file names as ' + ', '.join(same) + ': possibly two revisions of one board; ask which is current')

    # 7. panels: E3 schematic + BOM by drawing number or name stem ----------------------------------------
    schs = [f for f in files if f['kind'] == 'possible E3 schematic PDF']

    def stem(p):
        s = os.path.splitext(_base(p))[0].lower()
        s = re.sub(r'(?<![a-z])(bom|parts?[\s_-]*list|partslist|bill[\s_-]*of[\s_-]*materials|schematics?|sch|drawings?|dwg)(?![a-z])', ' ', s)
        return ' '.join(re.findall(r'[a-z0-9]+', s))

    def numbers(p, f):
        toks = set(re.findall(r'[a-z0-9]*\d[a-z0-9]*(?:-[a-z0-9]+)+', _base(p).lower()))
        toks |= {t.lower() for t in f.get('_tokens', [])}
        return {t for t in toks if len(t) >= 5}
    pairs = collections.defaultdict(list)
    for sf in schs:
        for bf in left_boms:
            why = []
            if stem(sf['path']) and stem(sf['path']) == stem(bf['path']): why.append(f'same name stem "{stem(sf["path"])}"')
            common = numbers(sf['path'], sf) & numbers(bf['path'], bf)
            if common: why.append('shared drawing number ' + ', '.join(sorted(common)))
            if why: pairs[sf['path']].append((bf['path'], why))
    bom_hits = collections.Counter(b for v in pairs.values() for b, _ in v)
    paired = set()
    for sf in schs:
        cands = pairs.get(sf['path'], [])
        if len(cands) == 1 and bom_hits[cands[0][0]] == 1:
            b, why = cands[0]
            num = _number_token(*[t for w in why for t in re.findall(r'shared drawing number (\S+)', w)]) or stem(sf['path'])
            name = _slug(num)
            n, k = name, 2
            while n in used: n = f'{name}-{k}'; k += 1
            used.add(n)
            out.append(dict(name=n, kind='panel', status='ok', confirmed=False,
                            members=[dict(path=sf['path'], role='schematic'), dict(path=b, role='bom')],
                            evidence=[f'{_base(sf["path"])} + {_base(b)}: ' + '; '.join(why),
                                      'schematic test is a heuristic (' + '; '.join(sf.get('saw', [])) + '): confirm on a rendered page'],
                            revision=''))
            paired |= {sf['path'], b}
        else:
            reason = ('possible E3 schematic with no BOM matched by drawing number or name stem' if not cands else
                      'possible E3 schematic matching more than one BOM, or a BOM shared with another schematic: '
                      + ', '.join(_base(b) for b, _ in cands))
            unplaced.append(dict(path=sf['path'], reason=reason))
    for f in left_boms:
        if f['path'] in paired: continue
        r = 'BOM matched no board or schematic'
        if f.get('_taken'): r = 'BOM not attached: ' + f['_taken']
        elif f.get('_bom_scores'): r += ': designator overlap with boards ' + ', '.join(f'{s:.2f}' for s, _ in f['_bom_scores'][:3])
        unplaced.append(dict(path=f['path'], reason=r))
    _supporting(out, files, unplaced, folder)
    return out, unplaced


GENERIC_WORDS = {'panel', 'panels', 'asbuilt', 'as', 'built', 'rev', 'schematic', 'schematics', 'bom', 'drawing', 'dwg'}
NOT_SUPPORTING = {'job.json', 'members.csv'}


def _depth(a, b):
    """Leading folder components two relative folders share ('' is the job folder)."""
    pa, pb = [x for x in a.split('/') if x], [x for x in b.split('/') if x]
    n = 0
    while n < min(len(pa), len(pb)) and pa[n] == pb[n]: n += 1
    return n


def _bundle_manifest(path):
    """A PCB bundle's members list (members.csv, perhaps renamed): header filename,role,..."""
    if not path.lower().endswith('.csv'): return False
    try:
        with open(path, encoding='utf-8-sig', errors='replace') as fh:
            head = fh.readline().strip().lower().replace(' ', '')
    except OSError:
        return False
    return head.startswith('filename,role')


def _supporting(groups, files, unplaced, folder):
    """Each panel's "supporting" files: the job's other documents (field wiring, P&ID, equipment BOM, specs,
    datasheets.csv, ...) that a split copies along with the panel. A file goes to the panels nearest to it in
    the folder tree; a file nearer to a board's files, or whose name carries a board's number, is left out. A
    name that holds a word only some panels' names have (north, south) sends it to those panels only; otherwise
    it goes to every nearest panel (a shared document). A file in a folder above both a board's and a panel's
    files is left out as unclear. Nothing is read; the list is a proposal to confirm."""
    panels = [g for g in groups if g['kind'] == 'panel']
    if not panels: return
    boards = [g for g in groups if g['kind'] == 'board']
    kinds = {f['path']: f['kind'] for f in files}
    # an unplaced E3 schematic is probably another panel's drawing: not supporting. An unplaced BOM (an
    # equipment or instrument list) is.
    taken = {m['path'] for g in groups for m in g['members']} | \
            {u['path'] for u in unplaced if u.get('path') and kinds.get(u['path']) != 'BOM'}
    dirs = {g['name']: {os.path.dirname(m['path']) for m in g['members']} for g in groups}
    btok = set()
    for b in boards:
        n = b['name'].lower()
        btok |= {n, '-'.join(n.split('-')[:2])}
    btok = {t for t in btok if len(t) >= 5}
    words = {g['name']: set(re.findall(r'[a-z]{3,}', g['name'].lower())) - GENERIC_WORDS for g in panels}
    common = set.intersection(*words.values()) if words else set()
    own = {k: v - common for k, v in words.items()}
    for g in panels: g['supporting'] = []
    for f in files:
        p = f['path']
        if p in taken or _base(p).lower() in NOT_SUPPORTING or _bundle_manifest(os.path.join(folder, p)): continue
        if f['kind'].startswith('Altium') or f['kind'] in ALTIUM_UNREAD.values() or f['kind'].startswith('netlist'): continue
        name = _base(p).lower()
        if any(t in name for t in btok): continue
        d = os.path.dirname(p)
        near = lambda g: max(_depth(d, x) for x in dirs[g['name']])
        best_b = max((near(b) for b in boards), default=-1)
        best_p = max(near(g) for g in panels)
        if best_b > best_p: continue
        scope = [g for g in panels if near(g) == best_p]
        inside = lambda g: any(d == x or d.startswith(x + '/') or not x for x in dirs[g['name']])
        if best_b == best_p and not any(inside(g) for g in scope): continue    # above both boards and panels: unclear
        hit = [g for g in scope if any(re.search(rf'(?<![a-z]){w}(?![a-z])', name) for w in own[g['name']])]
        for g in hit or scope: g['supporting'].append(p)


# ---------------- survey ---------------------------------------------------------------------------------

def survey(folder):
    folder = os.path.abspath(folder)
    if not os.path.isdir(folder): sys.exit(f'{folder} is not a folder')
    paths = []
    for root, dirs, fs in os.walk(folder):
        dirs[:] = sorted(d for d in dirs if d not in SKIP_DIRS
                         and not (d == 'specs' and os.path.isfile(os.path.join(root, d, 'manifest.csv'))))
        paths += [os.path.join(root, f) for f in sorted(fs)]
    files = [classify(folder, p) for p in paths]
    groups, unplaced = propose(folder, files)
    for f in files:
        for k in [k for k in f if k.startswith('_')]: del f[k]
    doc = dict(schema=SCHEMA, folder=folder, generated=datetime.datetime.now().isoformat(timespec='seconds'),
               note='Proposals only. Confirm or correct each group with the user, set "confirmed": true, then run '
                    'intake.py --write-job. Re-running the survey overwrites this file.',
               groups=groups, unplaced=unplaced,
               unsupported=[dict(path=f['path'], kind=f['kind'], reader=f['reader']) for f in files if f['reader'].startswith('none yet')],
               files=files)
    out = os.path.join(folder, WORK)
    os.makedirs(out, exist_ok=True)
    fn = os.path.join(out, 'intake.json')
    with open(fn, 'w', encoding='utf-8') as fh:
        json.dump(doc, fh, indent=1, ensure_ascii=False)
    return doc, fn


def mixed(groups):
    """More than one board, or boards beside panels: their results cannot share one board-graph/ folder.
    Several panels alone are a normal panel job (one review, one builds.json)."""
    n = collections.Counter(g.get('kind') for g in groups)
    return n['board'] > 1 or (n['board'] and n['panel'])


def _kinds(groups):
    n = collections.Counter(g.get('kind') for g in groups)
    return ' and '.join(f'{n[k]} {k}{"s" if n[k] > 1 else ""}' for k in ('board', 'panel') if n[k])


def summary(doc):
    lines = [f'{len(doc["files"])} files: ' + ', '.join(f'{n} {k}' for k, n in collections.Counter(f['kind'] for f in doc['files']).most_common())]
    for g in doc['groups']:
        roles = collections.Counter(m['role'] for m in g['members'])
        lines.append(f'{g["kind"]} "{g["name"]}" [{g["status"]}]: ' + ', '.join(f'{n} {r}' for r, n in roles.items()))
        lines += [f'    - {e}' for e in g['evidence']]
        lines += [f'    + supporting: {x}' for x in g.get('supporting', [])]
    for u in doc['unplaced']:
        lines.append(f'unplaced: {u.get("path") or u.get("missing")}: {u["reason"]}')
    for u in doc['unsupported']:
        lines.append(f'no reader yet: {u["path"]} ({u["kind"]})')
    if mixed(doc['groups']):
        lines.append(f'mixed folder: {_kinds(doc["groups"])} would share one board-graph/ folder; after confirming them, '
                     'run --split to copy each into its own bundle folder')
    return '\n'.join(lines)


# ---------------- job.json from confirmed groups -------------------------------------------------------------

def write_job(folder, replace=False):
    folder = os.path.abspath(folder)
    fn = os.path.join(folder, WORK, 'intake.json')
    if not os.path.exists(fn): sys.exit(f'{fn} not found: run intake.py --folder {folder} first')
    doc = json.load(open(fn, encoding='utf-8'))
    conf = [g for g in doc.get('groups', []) if g.get('confirmed') is True]
    if not conf:
        sys.exit('refused: no group in intake.json is marked "confirmed": true; confirm the groups with the user first')
    problems = []
    for g in conf:                     # hand-edited groups: refuse clearly rather than crash
        if not isinstance(g.get('members'), list) or not all(isinstance(m, dict) and m.get('path') and m.get('role') for m in g['members']):
            sys.exit(f'refused: group {g.get("name")!r} needs "members" as a list of {{"path", "role"}}')
        g.setdefault('name', '')
    names = [g['name'] for g in conf]
    for n in {n for n in names if names.count(n) > 1}: problems.append(f'{n}: more than one confirmed group has this name')
    for g in conf:
        if not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9_.-]*', g.get('name') or ''): problems.append(f'{g.get("name")!r}: not a usable name (letters, digits, _ . - only, starting with a letter or digit; try {usable_name(g.get("name"))!r})')
        if g.get('kind') not in ('board', 'panel'): problems.append(f'{g["name"]}: kind must be board or panel')
        for m in g['members']:
            if not os.path.exists(os.path.join(folder, m['path'])): problems.append(f'{g["name"]}: {m["path"]} not found')
    if problems: sys.exit('refused:\n  ' + '\n  '.join(problems))
    jf = os.path.join(folder, 'job.json')
    if os.path.exists(jf):
        job = json.load(open(jf, encoding='utf-8'))
    elif all(g.get('kind') == 'board' for g in conf):
        # boards only (a PCB bundle): no panel settings, just what the datasheet steps and pcb_graph.py read
        job = dict(job=os.path.basename(folder), cad='altium', panels={}, boards={},
                   datasheet_index='datasheets.csv', pn_aliases={})
    else:
        job = json.load(open(os.path.join(HERE, '..', 'templates', 'job.template.json'), encoding='utf-8'))
        job['job'] = os.path.basename(folder); job['drawing'] = ''; job['panels'] = {}
    job.setdefault('panels', {})
    existing = {n for n in job.get('panels', {})} | {n for n in job.get('boards', {})}
    taken = [n for n in names if n in existing]
    if taken and not replace:
        sys.exit(f'refused: job.json already has entries named {", ".join(taken)}; rename the groups in intake.json, '
                 'or pass --replace to overwrite them')
    added = []
    for g in conf:
        role = collections.defaultdict(list)
        for m in g['members']: role[m['role']].append(m['path'])
        job.get('panels', {}).pop(g['name'], None); job.get('boards', {}).pop(g['name'], None)
        if g['kind'] == 'board':
            sh = role.get('schematic sheet', [])
            if not sh: sys.exit(f'refused: board {g["name"]} has no member with role "schematic sheet"')
            infos = {s: read_schdoc(os.path.join(folder, s)) for s in sh}
            cl = _clashes(sh, infos)
            if cl: sys.exit(f'refused: board {g["name"]}: designators on more than one sheet: {_short(cl)}; '
                            'split the group in intake.json first')
            for r in ('netlist', 'bom'):
                if len(role.get(r, [])) > 1: sys.exit(f'refused: board {g["name"]} has more than one {r}')
            B = dict(schdoc=sorted(sh, key=_natural))
            if role.get('netlist'): B['netlist'] = role['netlist'][0]
            if role.get('bom'): B['bom'] = role['bom'][0]
            if role.get('schematic pdf'): B['schematic_pdf'] = role['schematic pdf'][0]
            if role.get('project'): B['project'] = role['project'][0]
            if g.get('revision'): B['revision'] = g['revision']
            job.setdefault('boards', {})[g['name']] = B
        else:
            if len(role.get('schematic', [])) != 1 or len(role.get('bom', [])) != 1:
                sys.exit(f'refused: panel {g["name"]} needs exactly one "schematic" and one "bom" member')
            P = dict(schematic=role['schematic'][0], bom=role['bom'][0], revision=g.get('revision', ''))
            fw = [x for x in g.get('supporting', []) if x.lower().endswith('.pdf')
                  and re.search(r'field[\s_-]*(device[\s_-]*)?wiring', _base(x), re.I)]
            if len(fw) == 1: P['field_wiring'] = fw[0]
            job['panels'][g['name']] = P
        added.append(f'{g["kind"]} {g["name"]}')
    warns = _duplicates(job, {g['name'] for g in conf}, folder)
    with open(jf, 'w', encoding='utf-8') as fh:
        json.dump(job, fh, indent=1, ensure_ascii=False)
    for w in warns: print('warning: ' + w)
    skipped = [str(g.get('name')) for g in doc.get('groups', []) if g.get('confirmed') is not True]
    print(f'wrote {jf}: ' + ', '.join(added) + (f'; not confirmed, left out: {", ".join(skipped)}' if skipped else ''))


def _entry_files(e, folder):
    """The drawings a job.json entry reads: a panel's schematic, a board's sheets (list or folder/glob)."""
    norm = lambda p: os.path.normcase(os.path.normpath(os.path.join(folder, str(p).replace('\\', '/'))))
    if not isinstance(e, dict): return set()
    if e.get('schematic'): return {norm(e['schematic'])}
    sch = e.get('schdoc') or []
    if isinstance(sch, dict):
        import glob
        return {norm(os.path.relpath(f, folder)) for f in glob.glob(os.path.join(folder, sch.get('folder', '.'), sch.get('glob', '*.SchDoc')))}
    return {norm(p) for p in ([sch] if isinstance(sch, str) else sch)}


def _duplicates(job, new_names, folder):
    """Warnings for new entries that read the same drawings as another entry already in job.json."""
    out = []
    entries = [(k, n, e) for k in ('panels', 'boards') for n, e in (job.get(k) or {}).items()]
    for k, n, e in entries:
        if n not in new_names: continue
        mine = _entry_files(e, folder)
        for k2, n2, e2 in entries:
            if n2 == n or n2 in new_names: continue
            both = mine & _entry_files(e2, folder)
            if both:
                out.append(f'{k[:-1]} {n} reads the same drawings as {k2[:-1]} {n2} already in job.json '
                           f'({len(both)} file{"s" if len(both) > 1 else ""}); keep one of them, or it is reviewed twice')
    return out


def _split_target(g, path):
    """Where --split puts a group's file, relative to its new folder: board files under files/; a panel's
    drawings and supporting files keep their layout below the folder they all share (4UV/files/x.pdf and
    4UV/where-used/y.csv become files/x.pdf and where-used/y.csv)."""
    if g.get('kind') == 'board': return 'files/' + _base(path)
    paths = [m['path'] for m in g.get('members', [])] + list(g.get('supporting', []))
    dirs = [[x for x in os.path.dirname(p).split('/') if x] for p in paths]
    root = []
    for parts in zip(*dirs) if dirs else []:
        if len(set(parts)) != 1: break
        root.append(parts[0])
    pre = '/'.join(root)
    return path[len(pre) + 1:] if pre else path


def split(folder, dest=None):
    """Copy each confirmed group into <dest>/<name>/ and set it up there (intake.json + job.json)."""
    import shutil
    folder = os.path.abspath(folder)
    fn = os.path.join(folder, WORK, 'intake.json')
    if not os.path.exists(fn): sys.exit(f'{fn} not found: run intake.py --folder {folder} first')
    doc = json.load(open(fn, encoding='utf-8'))
    conf = [g for g in doc.get('groups', []) if g.get('confirmed') is True]
    if not conf:
        sys.exit('refused: no group in intake.json is marked "confirmed": true; confirm the groups with the user first')
    dest = os.path.abspath(dest or os.path.join(folder, '_bundles'))
    problems = []
    for g in conf:
        if not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9_.-]*', g.get('name') or ''): problems.append(f'{g.get("name")!r}: not a usable name (letters, digits, _ . - only, starting with a letter or digit; try {usable_name(g.get("name"))!r})')
        elif os.path.exists(os.path.join(dest, g['name'])): problems.append(f'{os.path.join(dest, g["name"])} already exists')
        if g.get('status') == 'conflict': problems.append(f'{g.get("name")}: still marked conflict; split the group in intake.json first')
        base = [_split_target(g, m['path']).lower() for m in g.get('members', [])] + \
               [_split_target(g, x).lower() for x in g.get('supporting', [])]
        for b in {b for b in base if base.count(b) > 1}: problems.append(f'{g.get("name")}: two files would be copied to {b}')
        for x in [m['path'] for m in g.get('members', [])] + list(g.get('supporting', [])):
            if not os.path.isfile(os.path.join(folder, x)): problems.append(f'{g.get("name")}: {x} not found')
    if problems: sys.exit('refused, nothing copied:\n  ' + '\n  '.join(problems))
    made = []
    for g in conf:
        sub = os.path.join(dest, g['name'])
        os.makedirs(sub, exist_ok=True)
        moved = {}
        for x in [m['path'] for m in g['members']] + list(g.get('supporting', [])):
            to = _split_target(g, x)
            os.makedirs(os.path.dirname(os.path.join(sub, to)), exist_ok=True)
            shutil.copy2(os.path.join(folder, x), os.path.join(sub, to))
            moved[x] = to
        members = [dict(m, path=moved[m['path']]) for m in g['members']]
        one = dict(g, members=members, confirmed=True, supporting=[moved[x] for x in g.get('supporting', [])],
                   evidence=list(g.get('evidence', [])) + [f'copied by --split from {os.path.relpath(folder, sub)}'])
        os.makedirs(os.path.join(sub, WORK), exist_ok=True)
        sd = dict(doc, folder=sub, groups=[one], unplaced=[], unsupported=[],
                  files=[dict(f, path=moved[f['path']]) for f in doc.get('files', []) if f['path'] in moved])
        sd['split_from'] = folder
        with open(os.path.join(sub, WORK, 'intake.json'), 'w', encoding='utf-8') as fh:
            json.dump(sd, fh, indent=1, ensure_ascii=False)
        write_job(sub)
        made.append(sub)
    print(f'split {len(made)} groups into {dest}; the originals in {folder} are unchanged')


if __name__ == '__main__':
    a = sys.argv[1:]
    if len(a) >= 2 and a[0] == '--folder':
        d, fn = survey(a[1])
        print(summary(d)); print(f'wrote {fn}')
    elif len(a) >= 2 and a[0] == '--write-job':
        write_job(a[1], replace='--replace' in a[2:])
    elif len(a) >= 2 and a[0] == '--split':
        split(a[1], a[a.index('--dest') + 1] if '--dest' in a[2:-1] else None)
    else:
        sys.exit(__doc__)
