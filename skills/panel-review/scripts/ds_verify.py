"""Check that a downloaded datasheet is the right one for a part number.

    python ds_verify.py <pdf> <part number> [--mfr <name>] [--json]
    python ds_verify.py --manifest <specs/manifest.csv>      (every row; writes verdict and evidence back)

Reads the PDF text with pymupdf and reports a verdict, the evidence (page numbers and snippets), whether
the manufacturer's name appears, the document revision or date, and any preliminary / draft / obsolete /
not-recommended marking on the first pages.

Verdicts (the datasheet rules in references/datasheets.md):
  exact        the full ordering code appears (case ignored; not part of a longer code) on a page that says
               what the document is: page 1 or 2, or an ordering page.
  decoded      the family stem appears on such a page, and one ordering page that holds the stem accounts
               for every remaining segment.
  family-only  the family stem appears on such a page, but no ordering page accounts for the rest.
  wrong        no family stem on such a page (a code met only in a related-parts table, an application note
               or a table of contents is another part, mentioned), or the document names the same family
               with a different model number and never this one (QX32A105 when the BOM says QX32A115).
  unreadable   no text layer (a scan): read it by eye.

Segmentation (generic; no vendor tables):
  1. The code is split on anything that is not a letter or digit (a '.' between digits stays, as in 12.000).
     Each chunk is split into runs: a value code (digits, one of R K M G P N U, digits: 4K99, 4R7) stays whole;
     otherwise letters and digits are separate runs (QX32A105RBT6 -> QX 32 A 105 RBT 6).
  2. The family stem is the longest prefix of the code, ending at a run boundary, that holds a digit, is at
     least 3 characters, and starts a word on page 1-2 or an ordering page (QX32A105, XT05). On an
     ordering page a two-run stem (series letters + a number) may be listed as separate fields (RS0805:
     "RS  XXXX ..." with the sizes "0805" below).
     Ordering pages are pages that mention ordering information, orderable part numbers, a part-numbering
     system, part identification, how to order or similar, and are not related-parts or cross-reference pages.
  3. If the first run after the stem is a number and the document writes the stem followed by other numbers
     but never by this one, the document is for a different model: wrong.
  4. On an ordering page that holds the stem (read with the next page, for tables that run over) each
     remaining run must be accounted for:
       - consecutive runs the page lists as one piece count together ("7W = 7 inch reel" for 7 + W);
       - a run of 2+ characters appears as a whole (no letter next to a letter run, no digit next to a
         digit run): "07 = 7 inch reel", "105: 105 family";
       - a single character is defined: "R = 64 pins", "T: 3k pcs / reel", "Letter L ...";
       - a letter run that is not found whole is split into single letters, each defined (RBT -> R, B, T);
       - a value (4K99, 4R7, 32.768) is accounted for when the page explains values (value, resistance,
         capacitance, inductance or frequency).
     A code is decoded when one ordering page accounts for every run. This is evidence, not proof: the
     snippets show which page to read.
"""
import csv, json, os, re, sys

ORDER_PAGE = re.compile(r'order(ing)?\s+(information|code|example|guide|number)|how\s+to\s+order|orderable|'
                        r'part\s+number(ing)?\s+(system|guide|scheme|information|explanation|description)|global\s+part\s+number|'
                        r'part\s+identification|product\s+code|type\s+designation|ordering\b|options\s+and\s+part', re.I)
MENTION = re.compile(r'related\s+(parts|products|devices)|companion|compatible|comparison|compared|migrat|replace|'
                     r'alternative|second\s+source|upgrade', re.I)
RELATED = re.compile(r'related\s+(parts|products|devices)|companion\s+(parts|devices)|similar\s+(parts|products)|cross[\s-]reference', re.I)
VALUE_CUE = re.compile(r'\bvalue\b|resistance|capacitance|inductance|frequency|freq\.', re.I)
MARKINGS = re.compile(r'\b(preliminary|advance\s+information|product\s+preview|draft|obsolete|discontinued|end\s+of\s+life|'
                      r'not\s+recommended\s+for\s+new\s+designs?|NRND)\b', re.I)
REVISION = [re.compile(p, re.I) for p in (
    r'\b(?:DS|DocID)\s?\d{3,6}\s+Rev\s+\d+\b', r'\bRev(?:ision)?\.?\s*[:#]?\s*[A-Z]?\d*[A-Z0-9.]*\s*(?:[,–-]\s*)?'
    r'(?:\d{1,2}[/.-]\d{1,2}[/.-]\d{2,4}|(?:Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec)[a-z]*\.?\s+(?:\d{1,2},?\s+)?\d{4})',
    r'\bREVISED:?\s*[\d/.-]{6,10}', r'\b(?:Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec)[a-z]*\.?\s+(?:\d{1,2},?\s+)?(?:19|20)\d{2}\s+V\.?\s?\d+',
    r'\bRev(?:ision)?\.?\s+[A-Z0-9]{1,4}\b', r'\b(?:Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec)[a-z]*\.?\s+(?:19|20)\d{2}\b')]
VALUE_RUN = r'\d+[RKMGPNU]\d+'


def runs(code):
    """The code split into runs (see the module docstring)."""
    out = []
    for chunk in re.findall(r'\d+(?:\.\d+)+|[A-Za-z0-9]+', code):
        if re.fullmatch(r'\d+(?:\.\d+)+', chunk): out.append(chunk); continue
        out += re.findall(VALUE_RUN + r'|[A-Za-z]+|\d+', chunk, re.I)
    return [r.upper() for r in out]


def _flex(s):
    """Regex for s with optional whitespace between characters (text extraction splits codes: '32. 768')."""
    return r'\s?'.join(re.escape(c) for c in s)


def _whole(run):
    """Regex that finds a run as a whole: a letter run not touching letters, a digit run not touching digits
    (nor part of a decimal number: 05 is not found in 0.05)."""
    a = r'(?<![A-Za-z])' if run[0].isalpha() else r'(?<![0-9])(?<![0-9]\.)'
    b = r'(?![A-Za-z])' if run[-1].isalpha() else r'(?![0-9])(?!\.[0-9])'
    return re.compile(a + _flex(run) + b, re.I)


def _defined(ch):
    return re.compile(r'(?<![A-Za-z0-9])' + re.escape(ch) + r'\s*[=:]|\b(?:letter|code(?:\s+of)?)\s+' + re.escape(ch) + r'\b', re.I)


def _snip(text, m, width=70):
    s = text[max(0, m.start() - width // 2): m.end() + width // 2]
    return re.sub(r'\s+', ' ', s).strip()


def _is_value(run):
    return bool(re.fullmatch(VALUE_RUN, run, re.I) or re.fullmatch(r'\d+(?:\.\d+)+', run))


def verify(pdf, pn, mfr=None):
    try:
        import pymupdf
    except ImportError:
        sys.exit('ds_verify.py: the Python package pymupdf is not installed; install it with: python -m pip install pymupdf')
    pn = (pn or '').strip()
    res = dict(file=os.path.basename(pdf), part_number=pn, verdict='', evidence=[], manufacturer=None, revision='', markings=[])
    if not re.search(r'[A-Za-z0-9]', pn):
        res.update(verdict='no part number', evidence=['no part number given']); return res
    try:
        d = pymupdf.open(pdf)
        if d.needs_pass: raise ValueError('password-protected')
        pages = [p.get_text() for p in d]
    except Exception as e:
        res.update(verdict='unreadable', evidence=[f'could not read: {type(e).__name__}: {e}'[:160]]); return res
    res['pages'] = len(pages)
    if sum(len(t.strip()) for t in pages) < 200:
        res.update(verdict='unreadable', evidence=['no text layer: a scanned or image-only PDF; read it by eye']); return res
    head = '\n'.join(pages[:2] + pages[-1:])
    for rx in REVISION:
        m = rx.search(head)
        if m: res['revision'] = re.sub(r'\s+', ' ', m.group(0)).strip(); break
    for i, t in enumerate(pages[:3]):
        for m in MARKINGS.finditer(t):
            res['markings'].append(f'p{i + 1}: {_snip(t, m)}')
    if mfr:
        word = next((w for w in re.findall(r'[A-Za-z]{3,}', mfr) if w.lower() not in ('inc', 'ltd', 'the', 'corp', 'electronics', 'electric', 'group')), mfr)
        hit = next((i + 1 for i, t in enumerate(pages) if re.search(re.escape(word), t, re.I)), None)
        res['manufacturer'] = f'"{word}" on p{hit}' if hit else f'"{word}" not found'
    # Pages where the document says what it is: pages 1-2 and ordering pages. A code found only elsewhere is
    # mentioned (a companion or related part, a table of contents), not described.
    order_pages = [i for i, t in enumerate(pages) if ORDER_PAGE.search(t) and not RELATED.search(t)]
    ident = {0, 1} | set(order_pages)

    def own_hits(rx):
        """(page, snippet) of matches on identity pages, skipping mentions (related, compatible, migration ...)."""
        out, other = [], []
        for i, t in enumerate(pages):
            for m in rx.finditer(t):
                ctx = t[max(0, m.start() - 120): m.end() + 120]
                if i in ident and not MENTION.search(ctx):
                    out.append((i + 1, _snip(t, m))); break
                other.append((i + 1, _snip(t, m)))
        return out, other
    # exact ---------------------------------------------------------------------------------------------
    full = re.compile(r'(?<![A-Za-z0-9])' + _flex(pn) + r'(?![A-Za-z0-9])', re.I)
    own, elsewhere = own_hits(full)
    if own:
        res.update(verdict='exact', evidence=[f'p{p}: {s}' for p, s in own[:4]]); return res
    mentioned = [f'p{p}: {s}' for p, s in elsewhere[:3]]
    # stem ----------------------------------------------------------------------------------------------
    R = runs(pn)
    stem_n, stem_hits, stem_elsewhere = 0, [], []
    for n in range(len(R) - 1, 0, -1):          # the whole code was the exact test; a stem leaves something over
        s = ''.join(R[:n])
        if len(s) < 3 or not re.search(r'\d', s): continue
        tail = r'(?![0-9])' if s[-1].isdigit() else r'(?![A-Za-z])'      # TPS6120 is not the stem of TPS61200
        mine, found = own_hits(re.compile(r'(?<![A-Za-z0-9])' + re.escape(s) + tail, re.I))
        # on an ordering page a two-run stem may be laid out in fields ("RS  XXXX", with the sizes "0805 ..."
        # listed just below): the letters as a word, then the number within a few lines
        seen = {f[0] for f in mine}
        if n == 2 and R[0].isalpha() and R[1].isdigit():
            for i in order_pages:
                if i + 1 in seen: continue
                for m in _whole(R[0]).finditer(pages[i]):
                    if _whole(R[1]).search(pages[i][m.end(): m.end() + 300]):
                        mine.append((i + 1, f'runs {R[0]} + {R[1]} listed as fields: {_snip(pages[i], m)}')); break
        if mine:
            stem_n, stem_hits = n, sorted(mine); break
        if found and not stem_elsewhere: stem_elsewhere = [f'p{p}: {x}' for p, x in found[:3]]
    if not stem_n:
        ev = ['no family stem of ' + pn + ' (' + ' '.join(R) + ') appears on page 1-2 or an ordering page']
        if mentioned or stem_elsewhere:
            ev.append('mentioned only elsewhere, as another part would be: ' + ' | '.join(mentioned or stem_elsewhere))
        res.update(verdict='wrong', evidence=ev); return res
    stem, rest = ''.join(R[:stem_n]), R[stem_n:]
    res['evidence'].append(f'family stem {stem} on p' + ', p'.join(str(p) for p, _ in stem_hits[:6]) + f': {stem_hits[0][1]}')
    # a different model number of the same family --------------------------------------------------------------
    if rest and rest[0].isdigit():
        # model numbers the document gives itself: on pages 1-2 or ordering pages, not in a mention
        other = sorted({m.group(1) for i, t in enumerate(pages) if i in ident
                        for m in re.finditer(r'(?<![A-Za-z0-9])' + re.escape(stem) + r'(\d+)', t, re.I)
                        if not MENTION.search(t[max(0, m.start() - 120): m.end() + 120])})
        if other and rest[0] not in other:
            res['verdict'] = 'wrong'
            res['evidence'].append(f'the document names {", ".join(stem + o for o in other[:5])} but never {stem}{rest[0]}')
            return res
    # decode on an ordering page ---------------------------------------------------------------------------------
    best = None
    stem_pages = {p - 1 for p, _ in stem_hits}
    for i in order_pages:                # an ordering page counts only when it holds this family's stem
        if i not in stem_pages and i + 1 not in stem_pages: continue
        page = pages[i] + '\n' + (pages[i + 1] if i + 1 < len(pages) else '')
        got, miss = [], []
        k = 0
        while k < len(rest):
            # a piece the page lists whole may span several runs ("7W" = 7 + W)
            span = next((j for j in range(min(len(rest), k + 3), k + 1, -1) if _whole(''.join(rest[k:j])).search(page)), None)
            if span:
                piece = ''.join(rest[k:span]); m = _whole(piece).search(page)
                got.append(f'{piece}: "{_snip(page, m, 40)}"'); k = span; continue
            r = rest[k]; k += 1
            if _is_value(r) and VALUE_CUE.search(page):
                got.append(f'{r} (value; the page explains value codes)'); continue
            if len(r) >= 2:
                m = _whole(r).search(page)
                if m: got.append(f'{r}: "{_snip(page, m, 40)}"'); continue
                if not r.isalpha(): miss.append(r); continue
            letters = list(r) if r.isalpha() else [r]
            ms = [_defined(c).search(page) for c in letters]
            if all(ms): got += [f'{c}: "{_snip(page, m, 40)}"' for c, m in zip(letters, ms)]
            else: miss.append(r)
        if best is None or len(miss) < len(best[2]): best = (i + 1, got, miss)
        if not miss: break
    if best and not best[2]:
        res['verdict'] = 'decoded'
        res['evidence'].append(f'ordering page p{best[0]} accounts for ' + ('every remaining run: ' + '; '.join(best[1]) if rest else 'the code (nothing after the stem)'))
    else:
        res['verdict'] = 'family-only'
        res['evidence'].append(f'no ordering page accounts for ' + ' '.join(best[2] if best else rest)
                               + (f' (best: p{best[0]})' if best else ' (no ordering-code page found)'))
    return res


def show(r):
    lines = [f'{r["file"]}  {r["part_number"]}: {r["verdict"].upper()}']
    lines += [f'    {e}' for e in r['evidence']]
    if r.get('manufacturer'): lines.append(f'    manufacturer: {r["manufacturer"]}')
    lines.append(f'    revision/date: {r.get("revision") or "not found"}')
    lines.append('    markings: ' + ('; '.join(r['markings']) if r.get('markings') else 'none on pages 1-3'))
    return '\n'.join(lines)


def run_manifest(fn):
    rows = list(csv.DictReader(open(fn, encoding='utf-8-sig')))
    base = os.path.dirname(os.path.abspath(fn))
    out = []
    for row in rows:
        row.pop(None, None)                      # cells beyond the header row
        f = (row.get('save_as') or '').strip()
        p = f if os.path.isabs(f) else os.path.join(base, f)
        if not f or not os.path.exists(p):
            row['verdict'], row['evidence'] = 'missing file', ''; out.append(row); continue
        try:
            r = verify(p, row.get('part_number') or '', row.get('vendor') or None)
        except Exception as e:                   # one bad file must not lose the batch
            r = dict(file=f, part_number=row.get('part_number') or '', verdict='unreadable',
                     evidence=[f'error: {type(e).__name__}: {e}'[:160]], revision='', markings=[])
        row['verdict'] = r['verdict']
        row['evidence'] = ' | '.join(r['evidence'] + ([f'revision {r["revision"]}'] if r['revision'] else []) + r['markings'])
        out.append(row); print(show(r))
    cols = [c for c in (list(rows[0]) if rows else []) if c is not None]
    for c in ('verdict', 'evidence'):
        if c not in cols: cols.append(c)
    with open(fn, 'w', newline='', encoding='utf-8-sig') as fh:
        w = csv.DictWriter(fh, fieldnames=cols, extrasaction='ignore'); w.writeheader(); w.writerows(out)
    print(f'wrote verdicts to {fn}')


if __name__ == '__main__':
    if hasattr(sys.stdout, 'reconfigure'): sys.stdout.reconfigure(encoding='utf-8', errors='replace')
    a, opts, pos = sys.argv[1:], {}, []
    i = 0
    while i < len(a):
        if a[i] in ('--manifest', '--mfr'):
            if i + 1 >= len(a): sys.exit(f'{a[i]} needs a value\n' + __doc__)
            opts[a[i]] = a[i + 1]; i += 2
        elif a[i] == '--json': opts['--json'] = True; i += 1
        else: pos.append(a[i]); i += 1
    if '--manifest' in opts and not pos:
        run_manifest(opts['--manifest'])
    elif len(pos) == 2:
        r = verify(pos[0], pos[1], opts.get('--mfr'))
        print(json.dumps(r, indent=1, ensure_ascii=False) if opts.get('--json') else show(r))
    else:
        sys.exit(__doc__)
