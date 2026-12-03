"""BOM readers. parse_bom(path) is the only way the scripts read a bill of materials.

It picks a reader by file type. Every reader returns a list of rows with the same keys:
pos, qty, pn, desc, sup (strings) and designations (list of device tags), plus optional extras.
  .pdf               E3.series parts list (columns Pos., Amount, Ident-No., Description, Supplier, Device)
  .xlsx .xlsm .csv   tabular BOM: the header row is found by column aliases (HEADER_ALIASES);
                     a panel in job.json can override it with bom_columns, bom_sheet, bom_header_row.
Tabular rows also carry des (the raw designator cell), row (spreadsheet row number), supplier_pn when
that column exists, and qty_mismatch: True when the designator count differs from the quantity.
"""
import re
import csv,os,sys

TABULAR = ('.xlsx', '.xlsm', '.csv')
HEADER_SCAN_ROWS = 20

# field -> header spellings, best first. Compared after _norm() (case, punctuation and spacing ignored).
HEADER_ALIASES = {
    'pn': ['manufacturer part number', 'mfr part number', 'mfg part number', 'mpn', 'part number', 'part no', 'ident no'],
    'qty': ['quantity', 'qty', 'amount'],
    'designations': ['designator', 'designators', 'reference', 'references', 'refdes', 'ref des', 'device'],
    'desc': ['description'],
    'sup': ['manufacturer', 'mfr', 'mfg', 'supplier'],
    'pos': ['item #', 'item', 'item no', 'pos'],
    'supplier_pn': ['supplier part number 1', 'supplier part number', 'supplier pn'],
}


def parse_bom(path, columns=None, sheet=None, header_row=None):
    """Rows of the BOM at path. For tabular files, columns/sheet/header_row override detection; when
    none is given and cfg (job.json) is loaded, the panel whose "bom" is this file supplies them."""
    ext = os.path.splitext(str(path))[1].lower()
    if ext == '.pdf':
        return _parse_e3_pdf(path)
    if ext in TABULAR:
        if columns is None and sheet is None and header_row is None:
            columns, sheet, header_row = _job_overrides(path)
        return _parse_tabular(path, columns, sheet, header_row)
    raise ValueError(f'{path}: parse_bom does not recognise {ext or "this file type"!r}; '
                     f'it reads .pdf (E3 parts list), {", ".join(TABULAR)}')


def _parse_e3_pdf(pdf):
    import pymupdf      # only PDFs need it; spreadsheet BOMs work without pymupdf installed
    d=pymupdf.open(pdf)
    rows=[]
    for pg in d:
        words=pg.get_text('words')  # x0,y0,x1,y1,w,block,line,wno
        # column x positions from header
        hdr={w[4]:w[0] for w in words if w[4] in('Pos.','Amount','Ident-No.','Description','Supplier','Device')}
        if 'Pos.' not in hdr: continue
        cols=[('pos',hdr['Pos.']-2),('qty',hdr['Amount']-2),('pn',hdr['Ident-No.']-2),('desc',hdr['Description']-2),('sup',hdr['Supplier']-2),('des',hdr['Device']-2)]
        hy=[w[3] for w in words if w[4]=='Pos.'][0]
        lines={}
        for w in words:
            if w[1]<=hy: continue
            key=round(w[1],0)
            lines.setdefault(key,[]).append(w)
        cur=None
        for y in sorted(lines):
            ws=sorted(lines[y],key=lambda w:w[0])
            rec={k:'' for k,_ in cols}
            for w in ws:
                c=[k for k,x in cols if w[0]>=x][-1]
                rec[c]+=(' ' if rec[c] else '')+w[4]
            if re.fullmatch(r'\d+',rec['pos']):
                cur=rec; rows.append(cur)
            elif cur:
                for k in ('pn','desc','sup','des'):
                    if rec[k]: cur[k]+=(' ' if k!='des' else '')+rec[k]
    for r in rows:
        r['designations']=[re.sub(r'\(\d+\)','',x).strip() for x in re.split(r'[,\s]+',r['des']) if x.strip()]
    return rows


# ---------------- tabular BOMs (.xlsx / .xlsm / .csv) ---------------------------------------------------

def _norm(s):
    return re.sub(r'[^a-z0-9#]+', ' ', str(s).lower()).strip()


def _cell(v):
    if v is None: return ''
    if isinstance(v, float) and v.is_integer(): v = int(v)
    return re.sub(r'\s+', ' ', str(v)).strip()


def _job_overrides(path):
    """bom_columns / bom_sheet / bom_header_row of the job.json panel whose bom is this file."""
    cfg = sys.modules.get('cfg')
    if cfg is None or not hasattr(cfg, 'J'): return None, None, None
    want = os.path.normcase(os.path.abspath(path))
    for p in cfg.J.get('panels', {}).values():
        if p.get('bom') and os.path.normcase(os.path.abspath(cfg.job_path(p['bom']))) == want:
            return p.get('bom_columns'), p.get('bom_sheet'), p.get('bom_header_row')
    return None, None, None


def _sheets(path, sheet):
    """(name, rows) for each candidate sheet; rows are lists of cell strings."""
    if str(path).lower().endswith('.csv'):
        raw = open(path, 'rb').read()
        for enc in ('utf-8-sig', 'cp1252', 'latin-1'):
            try: text = raw.decode(enc); break
            except UnicodeDecodeError: continue
        try: dialects = [csv.Sniffer().sniff(text[:4096], delimiters=',;\t'), csv.excel]
        except csv.Error: dialects = [csv.excel]
        for dialect in dialects:        # a wrong sniff (e.g. ';' in descriptions) falls back to plain commas
            yield os.path.basename(str(path)), [[_cell(c) for c in r] for r in csv.reader(text.splitlines(), dialect)]
        return
    import openpyxl
    wb = openpyxl.load_workbook(path, read_only=True, data_only=True)
    try:
        if sheet is not None:
            names = [wb.sheetnames[sheet] if isinstance(sheet, int) else sheet]
        else:
            names = [n for n in wb.sheetnames if not n.startswith('__')]
        for n in names:
            ws = wb[n]
            if hasattr(ws, 'reset_dimensions'): ws.reset_dimensions()   # some exporters store a wrong sheet size
            yield n, [[_cell(c) for c in r] for r in ws.iter_rows(values_only=True)]
    finally:
        wb.close()


def _map_header(cells, columns):
    """field -> column index for one candidate header row. columns (job.json bom_columns) maps a field to
    header text or a 0-based column index and wins over the aliases."""
    norm = [_norm(c) for c in cells]
    got, used = {}, set()
    for f, v in (columns or {}).items():
        if isinstance(v, int): got[f] = v; used.add(v)
        elif _norm(v) in norm: i = norm.index(_norm(v)); got[f] = i; used.add(i)
    for f, aliases in HEADER_ALIASES.items():
        if f in got: continue
        for a in aliases:
            i = next((i for i, h in enumerate(norm) if h == a and i not in used), None)
            if i is not None: got[f] = i; used.add(i); break
    return got


def _find_header(rows, columns, header_row):
    """(row index, mapping) of the header, or None. A header needs pn plus quantity or designators."""
    cand = [int(header_row) - 1] if header_row else range(min(HEADER_SCAN_ROWS, len(rows)))
    for i in cand:
        if not 0 <= i < len(rows): continue
        m = _map_header(rows[i], columns)
        if 'pn' in m and ('qty' in m or 'designations' in m):
            return i, m
    return None


def _parse_tabular(path, columns=None, sheet=None, header_row=None):
    for name, rows in _sheets(path, sheet):
        h = _find_header(rows, columns, header_row)
        if not h: continue
        hi, m = h
        out = []
        for ri in range(hi + 1, len(rows)):
            cells = rows[ri]
            get = lambda f: cells[m[f]] if f in m and m[f] < len(cells) else ''
            des = get('designations')
            designations = [d.lstrip('!') for d in re.split(r'[,\s]+', des) if d.lstrip('!')]
            pn = get('pn')
            if not pn and not designations: continue        # blank, notes or subtotal row
            r = dict(pos=get('pos') or str(len(out) + 1), qty=get('qty'), pn=pn, desc=get('desc'),
                     sup=get('sup'), des=des, designations=designations, row=ri + 1)
            if 'supplier_pn' in m: r['supplier_pn'] = get('supplier_pn')
            try: q = float(r['qty'])
            except ValueError: q = None
            if q is not None and designations and len(designations) != q: r['qty_mismatch'] = True
            out.append(r)
        return out
    return []
if __name__=='__main__':
    for f in sys.argv[1:]:
        rows=parse_bom(f); print(f,len(rows))
        for r in rows: print(r['pos'],r['qty'],r['pn'],'|',r['sup'],'|',r['designations'][:8],'|',r['desc'][:50],'| QTY MISMATCH' if r.get('qty_mismatch') else '')
