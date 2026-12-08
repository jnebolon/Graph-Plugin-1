"""Datasheet coverage: which BOM parts PDF Swallow really covers, and which still need a datasheet.

    python ds_coverage.py [--job <folder>] [--stems]

--stems prints, for every part still missing, the family stems to search PDF Swallow by (see stems()).

Scripts cannot call PDF Swallow, so Claude makes the calls and saves the results in the work folder:
  check_bom.json        the result of check_bom over the job's BOM part numbers, saved as returned
                        ({"results": [{"ipn", "found", "documents": [{"doc_id", "filename", "part_number"}],
                        "match_method"}]}); several results may be saved as a list of such objects.
  list_documents.json   optional: {"<part number>": ["<list_documents result text>", ...]}, the replies of
                        list_documents(part_number=...) and list_documents(filename=...) for parts check_bom
                        reported missing, by full code and by family stem, saved under the BOM part number.
                        Lines read: "[000123] file.pdf — <primary part#> | 12p | complete"; the manual-assignment
                        mark (" ✓") after the primary is ignored.

Reads every panel BOM (parse_bom) and board BOM (altium.board_rows) and writes
<work>/datasheet_status.csv, one row per part number:
  need     required | optional. Panel parts are required. A board part is optional when every designator
           prefix (the leading letters) is in the job's optional prefixes, and none is in its required
           prefixes (job.json "datasheet_need"; defaults below).
  library  covered  a document's own primary part number equals the BOM part number
                    (compared ignoring case, spaces and hyphens);
           check    a document was matched some other way (content, file name, a different variant):
                    confirm it in PDF Swallow before relying on it;
           missing  no document, by full code or by family stem;
           unchecked  the part number is not in check_bom.json (run check_bom on it).
A library match is a claim until the document's own part number is the BOM's; "check" rows are
confirmed by reading the document (panel-parts skill, section A).
"""
import collections, csv, json, os, re, sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import cfg

OPTIONAL_PREFIXES = ['R', 'C', 'FB', 'TP', 'FID', 'MH', 'H', 'PCB']    # passives, test points, fiducials, holes, bare board
NEED = cfg.J.get('datasheet_need', {})
OPT = {p.upper() for p in NEED.get('board_optional_prefixes', OPTIONAL_PREFIXES)}
REQ = {p.upper() for p in NEED.get('board_required_prefixes', [])}


DASHES = '-' + ''.join(chr(c) for c in list(range(0x2010, 0x2016)) + [0x2212, 0xAD])   # hyphen, dashes, minus, soft hyphen


def norm(pn):
    return re.sub(r'[\s' + re.escape(DASHES) + ']+', '', str(pn or '')).upper()


def prefix(ref):
    m = re.match(r'[A-Za-z]+', ref.lstrip('!'))
    return m.group(0).upper() if m else ''


def need_of(kinds, refs):
    if 'panel' in kinds: return 'required'
    pre = {prefix(r) for r in refs} - {''}
    if pre and pre <= OPT and not pre & REQ: return 'optional'
    return 'required'


def bom_parts():
    parts = collections.OrderedDict()

    def add(r, kind, where):
        pn = (r.get('pn') or '').strip()
        if not pn: return
        e = parts.setdefault(pn, dict(pn=pn, mfr=set(), supplier_pn=set(), refs=set(), kinds=set(), where=set()))
        if r.get('sup'): e['mfr'].add(r['sup'])
        if r.get('supplier_pn'): e['supplier_pn'].add(r['supplier_pn'])
        e['refs'].update(r.get('designations') or []); e['kinds'].add(kind); e['where'].add(where)
    from bom import parse_bom
    for p in cfg.PANELS:
        for r in parse_bom(cfg.job_path(cfg.panel(p)['bom'])): add(r, 'panel', p)
    if cfg.BOARDS:
        import altium
        for b in cfg.BOARDS:
            for r in altium.board_rows(cfg.board(b), cfg.job_path): add(r, 'board', b)
    return parts


def load_check_bom(fn):
    """{normalised part number: (raw ipn, found, documents, match_method)} from saved check_bom results."""
    doc = json.load(open(fn, encoding='utf-8'))
    out = {}

    def put(ipn, found, docs, method):            # several replies may name a part: found beats missing, documents add up
        k = norm(ipn)
        if not k: return
        old = out.get(k)
        if old and old[1] and not found: return
        if old and old[1] and found: docs, method = old[2] + docs, old[3] or method
        out[k] = (ipn, found, docs, method)
    for d in (doc if isinstance(doc, list) else [doc]):
        if not isinstance(d, dict): continue
        if isinstance(d.get('found'), dict):
            # A hand-written summary: {"found": {"<check_bom match_method>": [part numbers] or {part number: note}},
            # "missing": [...]}. Under "part_number_exact" check_bom matched the document's primary part number;
            # for other methods the note may give it as "primary <part number>".
            for method, got in d['found'].items():
                for ipn in got:
                    note = str(got[ipn]) if isinstance(got, dict) else ''
                    prim = re.search(r'primary\s+(\S+)', note)
                    num = re.match(r'\s*(\d{6})\s+(\S+)', note)
                    fname = re.match(r'\s*(?:\d{6}\s+)?([^\s,]+\.pdf)', note, re.I)
                    part = ipn if method == 'part_number_exact' else (prim.group(1) if prim else None)
                    put(ipn, True, [dict(part_number=part, doc_number=num.group(1) if num else '',
                                         filename=fname.group(1) if fname else '', note=note)], method)
            for ipn in d.get('missing', []): put(ipn, False, [], '')
            continue
        for r in d.get('results', []):
            put(r.get('ipn'), bool(r.get('found')), r.get('documents') or [], r.get('match_method') or '')
    return out


LINE = re.compile(r'\[(\d+)\]\s+(.+?)\s+—\s+(.+?)\s*(?:\||$)', re.M)


MARK = re.compile(r'\s*[✓✔]\s*$')   # PDF Swallow's manual-assignment mark after a primary part number


def primary(text):
    """The primary part number from a list_documents line field: '' for 'no part#', without the ✓ mark."""
    p = MARK.sub('', text.strip())
    return '' if p.lower() == 'no part#' else p


def stems(pn, minimum=4):
    """Family stems to search the library by when the full ordering code finds nothing, longest first.

    Datasheets are filed under a family or series name; BOMs carry the full ordering code with package,
    value, temperature and packing suffixes. The rule is generic (no vendor tables):
      1. The base is the code up to the first character other than a letter, digit or hyphen
         (an underscore, '#', '.', '(', '/' ...: these start packing, reel or value suffixes).
      2. Cut the base before each hyphen; the base itself is a stem too.
      3. Inside the first hyphen segment (the leading alphanumeric run), cut after each run of digits
         that letters follow (LT1994|CMS8, STM32|F401|RBT6).
    A stem is dropped when it is the full code itself, shorter than `minimum` characters, only digits,
    or ends in a hyphen segment of only digits (a value or quantity: ABS07-32 of ABS07-32.768KHZ).
    """
    code = re.sub(r'\s+', '', str(pn or ''))
    code = re.sub('[' + re.escape(DASHES) + ']', '-', code)
    base = re.match(r'[A-Za-z0-9-]*', code).group(0).strip('-')
    segs = base.split('-')
    cands = ['-'.join(segs[:i]) for i in range(1, len(segs) + 1)]
    head = segs[0]
    cands += [head[:i] for i in range(1, len(head)) if head[i - 1].isdigit() and head[i].isalpha()]
    out = set()
    for c in cands:
        if (c and c.upper() != code.upper() and len(c) >= minimum and not c.isdigit()
                and not c.split('-')[-1].isdigit()):
            out.add(c)
    return sorted(out, key=lambda c: (-len(c), c))


def load_list_documents(fn):
    """{normalised part number: [(doc number, file, primary or '')]} from saved list_documents replies."""
    if not os.path.exists(fn): return {}
    out = collections.defaultdict(list)
    for pn, replies in json.load(open(fn, encoding='utf-8')).items():
        for t in (replies if isinstance(replies, list) else [replies]):
            for m in LINE.finditer(str(t)):
                prim = primary(m.group(3))
                if (m.group(1), m.group(2), prim) not in out[norm(pn)]: out[norm(pn)].append((m.group(1), m.group(2), prim))
    return out


def classify(pn, cb, ld):
    """library, docs, files, method, primaries"""
    if norm(pn) not in cb: return 'unchecked', [], [], '', []
    _, found, docs, method = cb[norm(pn)]
    hits = ld.get(norm(pn), [])
    if found:
        prim = [d.get('part_number') or '' for d in docs]
        nums = [d.get('doc_number') or d.get('doc_id') or '' for d in docs]
        files = [d.get('filename') or '' for d in docs]
        if norm(pn) and not any(norm(p) == norm(pn) for p in prim):
            # check_bom matched by content or file name, but list_documents may show a document whose own
            # primary part number is the BOM part number (often hand-assigned, which check_bom does not see):
            # that document makes the part covered.
            exact = [h for h in hits if norm(h[2]) == norm(pn)]
            if exact:
                return ('covered', [h[0] for h in exact] + nums, [h[1] for h in exact] + files,
                        'list_documents', [h[2] for h in exact] + prim)
        lib = 'covered' if norm(pn) and any(norm(p) == norm(pn) for p in prim) else 'check'
        return lib, nums, files, method, prim
    if hits:
        prim = [h[2] for h in hits]
        lib = 'covered' if norm(pn) and any(norm(p) == norm(pn) for p in prim) else 'check'
        return lib, [h[0] for h in hits], [h[1] for h in hits], 'list_documents', prim
    return 'missing', [], [], '', []


def run():
    fn = cfg.path('check_bom.json')
    if not os.path.exists(fn):
        sys.exit(f'{fn} not found: run check_bom on the BOM part numbers and save the result there (panel-parts, section A)')
    cb, ld = load_check_bom(fn), load_list_documents(cfg.path('list_documents.json'))
    rows = []
    for pn, e in bom_parts().items():
        lib, docs, files, method, prim = classify(pn, cb, ld)
        refs = sorted(e['refs'], key=lambda s: [int(t) if t.isdigit() else t for t in re.split(r'(\d+)', s)])
        rows.append(dict(part_number=pn, manufacturer='; '.join(sorted(e['mfr'])), supplier_pn='; '.join(sorted(e['supplier_pn'])),
                         designators=' '.join(refs), used_in=' '.join(sorted(e['where'])), need=need_of(e['kinds'], e['refs']),
                         library=lib, doc_numbers=' '.join(docs), files='; '.join(files), match_method=method,
                         library_primary='; '.join(p or '(none)' for p in prim)))
    out = cfg.path('datasheet_status.csv')
    with open(out, 'w', newline='', encoding='utf-8-sig') as fh:
        w = csv.DictWriter(fh, fieldnames=list(rows[0]) if rows else ['part_number']); w.writeheader(); w.writerows(rows)
    return rows, out


if __name__ == '__main__':
    show_stems = '--stems' in sys.argv
    rows, out = run()
    c = collections.Counter(r['library'] for r in rows)
    print('library:', ', '.join(f'{k} {c[k]}' for k in ('covered', 'check', 'missing', 'unchecked') if c[k]))
    for lib in ('check', 'missing'):
        for need in ('required', 'optional'):
            pns = [r['part_number'] for r in rows if r['library'] == lib and r['need'] == need]
            if pns: print(f'{lib} + {need} ({len(pns)}): {", ".join(pns)}')
    print('wrote', out)
    if show_stems:
        print('family stems for missing parts (search list_documents by part_number and filename, longest first):')
        for r in rows:
            if r['library'] == 'missing':
                print(f"  {r['part_number']} ({r['need']}): {', '.join(stems(r['part_number'])) or '(none)'}")
