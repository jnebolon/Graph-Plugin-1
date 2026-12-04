"""Look for markups on every job drawing: PDF comments/annotations (ink, text boxes, clouds, stamps,
highlights), revision clouds and delta triangles drawn into the sheet, freehand pen strokes,
scanned or pasted-in images, off-palette colours, hidden layers, and markup words (DELETE, ADD,
HOLD, VERIFY ...). Also reads each document's revision block.

  python markups.py [--job <folder>]

Writes <work>/markups.json, crops of every hit to <work>/markups/*.png, contact sheets of every
page to <work>/markups/contact_*.png (for a visual skim), and <work>/markups_findings.json, which
collect.py merges into the findings. A clean result is reported too ("looked, found none").
"""
import re, sys, os, json, math, collections
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import cfg
if __name__ == '__main__': cfg.skip_without_panels('markups.py')
pymupdf = cfg.require('pymupdf')

WORDS = re.compile(cfg.J.get('markup_word_regex',
    r'\b(DELETE[DS]?|REMOVE[DS]?|ADD(ED)?|HOLD|VERIFY|TBD|TBC|FIELD\s+CHANGE|RED[\s-]?LINE[DS]?|MARK[\s-]?UP|REVISED|CHANGED?|CORRECT(ED|ION)|WAS\b|NOW\b|SEE\s+MARKUP|CLOUD(ED)?|PER\s+(RFI|EMAIL|FIELD))\b'), re.I)
BLACKS = {(0.0, 0.0, 0.0)} | {tuple(c) for c in cfg.J.get('style_colours', [[0.0, 0.0, 1.0], [0.0, 0.5, 0.0]])}   # E3: wires blue, off-page refs green

def docs():
    """Every PDF the job names, labelled by role."""
    out = []
    for p, P in cfg.J.get('panels', {}).items():
        for k in ('schematic', 'bom', 'field_wiring'):
            if P.get(k): out.append((f'{p} {k.replace("_", " ")}', cfg.job_path(P[k]), P.get('pages') if k == 'schematic' else None))
    if cfg.J.get('pid', {}).get('file'): out.append(('P&ID', cfg.job_path(cfg.J['pid']['file']), None))
    for x in cfg.J.get('markup_extra_docs', []): out.append((os.path.basename(x), cfg.job_path(x), None))
    seen = set(); res = []
    for lab, f, pg in out:
        if f not in seen and os.path.exists(f) and f.lower().endswith('.pdf'): seen.add(f); res.append((lab, f, pg))
    return res

def safe(s): return re.sub(r'\W+', '_', s).strip('_')

def col(c): return tuple(round(x, 2) for x in c) if c else None

def saturated(c):
    if not c or len(c) != 3: return False
    return max(c) - min(c) > 0.45

def is_cloud(p):
    """Revision cloud: a closed outline made of many short arcs (scallops)."""
    it = p['items']; arcs = [i for i in it if i[0] == 'c']
    if len(arcs) < 8 or len(arcs) < 0.7 * len(it): return False
    r = p['rect']
    if r.width < 15 or r.height < 15: return False
    lens = [math.dist(a[1], a[4]) for a in arcs]
    avg = sum(lens) / len(lens)
    first, last = it[0][1], it[-1][-1]
    closed = p.get('closePath') or math.dist((first.x, first.y), (last.x, last.y)) < max(6, avg)
    return closed and avg < max(r.width, r.height) / 4

def cloud_chains(paths, tol=1.5, min_frags=8):
    """Revision clouds that CAD/PDF exporters split into one small path per scallop.

    Collects short arc fragments (mostly Bezier curves, under 60 pt), joins fragments whose
    end points meet (within tol), and returns the bounding rectangles of closed chains of at
    least min_frags fragments: each fragment touches another at both of its ends."""
    frags = []
    for p in paths:
        it = p['items']
        if not it or len(it) > 6: continue
        nc = sum(1 for i in it if i[0] == 'c')
        if nc == 0 or nc < len(it) - 1: continue
        r = p['rect']
        if max(r.width, r.height) > 60 or p.get('fill'): continue
        a, b = it[0][1], it[-1][-1]
        frags.append((p, (a.x, a.y), (b.x, b.y)))
    if len(frags) < min_frags: return []
    # bucket end points for neighbour lookup
    grid = collections.defaultdict(list)
    for k, (_, a, b) in enumerate(frags):
        for pt in (a, b): grid[(round(pt[0] / tol), round(pt[1] / tol))].append((k, pt))
    def near(pt, k):
        gx, gy = round(pt[0] / tol), round(pt[1] / tol)
        out = set()
        for dx in (-1, 0, 1):
            for dy in (-1, 0, 1):
                for j, q in grid.get((gx + dx, gy + dy), []):
                    if j != k and math.dist(pt, q) <= tol: out.add(j)
        return out
    nb = [near(a, k) | near(b, k) for k, (_, a, b) in enumerate(frags)]
    ends_ok = [bool(near(a, k)) and bool(near(b, k)) for k, (_, a, b) in enumerate(frags)]
    seen, out = set(), []
    for k in range(len(frags)):
        if k in seen: continue
        comp, stack = [], [k]
        seen.add(k)
        while stack:
            x = stack.pop(); comp.append(x)
            for y in nb[x]:
                if y not in seen: seen.add(y); stack.append(y)
        if len(comp) >= min_frags and all(ends_ok[x] for x in comp):
            r = pymupdf.Rect(frags[comp[0]][0]['rect'])
            for x in comp: r |= frags[x][0]['rect']
            if r.width >= 20 and r.height >= 20: out.append((r, len(comp), frags[comp[0]][0].get('color')))
    return out

def is_freehand(p):
    """Pen stroke: a long run of tiny segments, not a symbol outline."""
    it = p['items']
    if len(it) < 15: return False
    segs = [math.dist(i[1], i[-1]) for i in it if i[0] in ('l', 'c')]
    if not segs: return False
    # many short segments that keep changing direction, not a closed symbol outline
    turns = 0
    pts = [i[1] for i in it if i[0] == 'l'] + ([it[-1][-1]] if it else [])
    for a, b, c in zip(pts, pts[1:], pts[2:]):
        v1 = (b.x - a.x, b.y - a.y); v2 = (c.x - b.x, c.y - b.y)
        if v1[0] * v2[1] - v1[1] * v2[0] != 0: turns += 1
    return (sum(segs) / len(segs) < 6.0 and turns > len(it) * 0.5 and p['rect'].width + p['rect'].height > 25
            and not p.get('fill') and not p.get('closePath'))

def is_delta(p, words):
    """Revision triangle: small closed 3-line path with a short label inside."""
    it = p['items']
    if len(it) not in (3, 4) or not all(i[0] == 'l' for i in it[:3]): return None
    r = p['rect']
    if not (5 < r.width < 30 and 5 < r.height < 30): return None
    inside = [w[4] for w in words if r.contains(pymupdf.Point((w[0] + w[2]) / 2, (w[1] + w[3]) / 2))]
    return inside[0] if inside and re.fullmatch(r'[0-9A-Z]{1,3}', inside[0]) else None

DATE = r'\d{1,2}[/.-]\d{1,2}[/.-]\d{2,4}'
def rev_block(pg, words):
    """Revision rows anywhere on the sheet: 'REV <id> <date> <who>' lines, plus 'rev N' mentions."""
    lines = collections.defaultdict(list)
    for w in words: lines[(round(w[1] / 4), round(w[0] / 300))].append(w)
    rows = []
    for k in sorted(lines, key=lambda k: (k[1], k[0])):
        t = ' '.join(x[4] for x in sorted(lines[k], key=lambda x: x[0]))
        m = re.search(r'\bREV(?:ISION)?\.?\s*([0-9A-Z]{1,3})\b.*?(' + DATE + ')', t, re.I)
        if m: rows.append(dict(rev=m.group(1), date=m.group(2), text=t[:100]))
    refs = sorted(set(m.group(0) for m in re.finditer(r'\b[\w-]*[ \t]?rev\.?[ \t]?\d+\b', pg.get_text('text'), re.I)))[:8]
    return rows, refs

def run():
    os.makedirs(cfg.path('markups'), exist_ok=True)
    hits = []; looked = []; contact = []; revs = {}
    # style palette per document: colours used on many pages are drawing style, not markup
    for lab, f, pages in docs():
        d = pymupdf.open(f)
        n = len(d) if not pages else (pages if isinstance(pages, int) else max(pages))
        n = min(n, len(d))
        ocg = d.get_ocgs() or {}
        hidden = [v.get('name') for v in ocg.values() if not v.get('on', True)]
        if hidden: hits.append(dict(doc=lab, file=os.path.basename(f), page=None, kind='hidden_layer', detail=f'layers switched off: {", ".join(hidden)}'))
        pages_with = collections.defaultdict(set)
        cache = []
        for i in range(n):
            pg = d[i]; dr = pg.get_drawings(); cache.append(dr)
            for p in dr:
                if p.get('color'): pages_with[col(p['color'])].add(i)
        style = {c for c, s in pages_with.items() if len(s) >= max(3, n // 4)} | BLACKS
        text_pages = collections.defaultdict(set)
        for j in range(n):
            for blk in d[j].get_text('dict')['blocks']:
                for ln in blk.get('lines', []):
                    for sp in ln['spans']: text_pages[sp['text'].strip()].add(j)
        rep_text = {t for t, s in text_pages.items() if len(s) >= max(3, n // 4)}
        skipped = collections.Counter()
        for i in range(n):
            pg = d[i]; A = pg.rect.width * pg.rect.height
            words = pg.get_text('words'); text = pg.get_text('text')
            def add(kind, rect, detail, **kw):
                h = dict(doc=lab, file=os.path.basename(f), page=i + 1, kind=kind, bbox=[round(x) for x in rect] if rect is not None else None, detail=detail, **kw)
                if rect is not None:
                    r = pymupdf.Rect(rect); r = pymupdf.Rect(r.x0 - 40, r.y0 - 40, r.x1 + 40, r.y1 + 40) & pg.rect
                    if r.width > 4 and r.height > 4:
                        fn = cfg.path('markups', f'{safe(lab)}_p{i + 1}_{len(hits)}.png')
                        cfg.save_png(pg.get_pixmap(matrix=pymupdf.Matrix(2.5, 2.5), clip=r), fn); h['crop'] = fn
                hits.append(h)
            # 1. PDF annotations (comments, ink, clouds, stamps)
            for a in pg.annots() or []:
                info = a.info; t = a.type[1]
                if t in ('Link', 'Widget', 'Popup'): continue
                add('annotation', a.rect, f'{t} annotation' + (f' by {info.get("title")}' if info.get('title') else '') + (f': "{info.get("content")[:200]}"' if info.get('content') else ''), annot_type=t)
            # 2. vector content: clouds, freehand, deltas, off-palette colour
            for cr, nfr, cc in cloud_chains(cache[i]): add('revision_cloud', cr, f'cloud outline drawn as {nfr} separate scallops, colour {col(cc)}')
            off = collections.defaultdict(list)
            arects = [a.rect for a in (pg.annots() or [])]
            for p in cache[i]:
                if any(ar.contains(p['rect']) or ar.intersects(p['rect']) and (ar & p['rect']).get_area() > 0.8 * max(p['rect'].get_area(), 1) for ar in arects): continue   # drawn by an annotation already reported
                c = col(p.get('color'))
                if is_cloud(p): add('revision_cloud', p['rect'], f'cloud outline ({len(p["items"])} arcs), colour {c}'); continue
                dl = is_delta(p, words)
                if dl: add('revision_delta', p['rect'], f'revision triangle "{dl}"'); continue
                if is_freehand(p): add('freehand', p['rect'], f'freehand stroke ({len(p["items"])} segments), colour {c}'); continue
                if c and c not in style and saturated(c): off[c].append(p['rect'])
            for c, rs in off.items():
                u = rs[0]
                for r in rs[1:]: u = u | r
                add('off_palette', u, f'{len(rs)} strokes in colour {c}, which appears on few pages of this document')
            # 3. images: scans, pasted markups (logos repeated on every page are skipped)
            for info in pg.get_image_info(xrefs=True):
                b = pymupdf.Rect(info['bbox']); frac = b.get_area() / A
                rep = sum(1 for j in range(min(n, 6)) if any(pymupdf.Rect(x['bbox']) == b for x in d[j].get_image_info()))
                if frac > 0.3: add('scanned_page', b, f'image covers {frac:.0%} of the page' + ('; page has no text layer' if len(words) < 5 else '') + ': pen-and-ink marks cannot be found by text, check by eye')
                elif frac > 0.002 and rep < 3 and (b.y1 < 0.15 * pg.rect.height or b.y0 > 0.85 * pg.rect.height) and b.width > 2.5 * b.height:
                    skipped['logo-like image in the page margin'] += 1
                elif frac > 0.002 and rep < 3: add('image', b, f'embedded image ({b.width:.0f}×{b.height:.0f} pt) not repeated on other pages: may be a pasted markup or photo')
            # 4. markup words in coloured text
            for blk in pg.get_text('dict')['blocks']:
                for ln in blk.get('lines', []):
                    for sp in ln['spans']:
                        if WORDS.search(sp['text']) and sp['text'].strip() not in rep_text:
                            cc = sp['color']; rgb = ((cc >> 16) & 255, (cc >> 8) & 255, cc & 255)
                            colored = max(rgb) - min(rgb) > 110
                            if colored or 'markup' in sp['text'].lower():
                                add('markup_text', sp['bbox'], f'"{sp["text"].strip()[:120]}" in colour #{cc:06x}')
            if i == 0:
                rows, refs = rev_block(pg, words)
                revs[lab] = dict(page=1, rows=rows, mentions=refs)
        # contact sheets: 6 pages per image for a visual skim
        for s in range(0, n, 6):
            imgs = [d[j].get_pixmap(matrix=pymupdf.Matrix(0.45, 0.45)) for j in range(s, min(n, s + 6))]
            w = max(p.width for p in imgs); h = max(p.height for p in imgs)
            sheet = pymupdf.Pixmap(pymupdf.csRGB, pymupdf.IRect(0, 0, w * 3, h * 2), 0); sheet.clear_with(255)
            for k, im in enumerate(imgs):
                im = pymupdf.Pixmap(pymupdf.csRGB, im) if im.n != 3 or im.alpha else im
                im.set_origin((k % 3) * w, (k // 3) * h); sheet.copy(im, im.irect)
            fn = cfg.path('markups', f'contact_{safe(lab)}_p{s + 1}-{min(n, s + 6)}.png'); cfg.save_png(sheet, fn); contact.append(fn)
        looked.append(dict(doc=lab, file=os.path.basename(f), pages=n, hits=sum(1 for h in hits if h['doc'] == lab), skipped=dict(skipped)))
    # ---- findings ------------------------------------------------------------------------------
    F = []
    tot_pages = sum(x['pages'] for x in looked)
    if not hits:
        F.append(dict(panels='all', severity='info', category='Markups', rule='markups', source='markups',
                      message=f'Looked for markups on {tot_pages} pages of {len(looked)} documents ({", ".join(x["doc"] for x in looked)}): PDF comments and ink, revision clouds and triangles, freehand strokes, off-palette colours, scanned or pasted images, hidden layers and markup words. Found none.'))
    else:
        by = collections.Counter(h['kind'] for h in hits)
        F.append(dict(panels='all', severity='review', category='Markups', rule='markups', source='markups',
                      message=f'Found {len(hits)} possible markups on {tot_pages} pages of {len(looked)} documents (' + ', '.join(f'{k.replace("_", " ")} {v}' for k, v in by.most_common()) + '). Each must be read and either carried into the review or dismissed: ' + '; '.join(f'{h["doc"]} p{h["page"]}: {h["detail"][:90]}' for h in hits[:12]) + (' …' if len(hits) > 12 else '') + '.'))
    sk = collections.Counter()
    for x in looked: sk.update(x.get('skipped', {}))
    if sk: F[0]['message'] += ' Skipped as drawing furniture: ' + ', '.join(f'{v} {k}' for k, v in sk.items()) + '.'
    for lab, r in revs.items():
        if not r['rows'] and not r['mentions']: continue
        latest = r['rows'][0]['rev'] if r['rows'] else None
        allrev = sorted({x['rev'] for x in r['rows']}, key=lambda v: (len(v), v))
        msg = f'{lab}: revision block lists ' + (', '.join(f'rev {x["rev"]} {x["date"]}' for x in r['rows']) if r['rows'] else 'no revision rows') + (f'; text mentions {", ".join(r["mentions"])}' if r['mentions'] else '') + '.'
        sev = 'info'
        p = lab.split(' ')[0]
        exp = str(cfg.J.get('panels', {}).get(p, {}).get('revision', ''))
        m = re.search(r'\d+', exp)
        if 'schematic' in lab and m and allrev and allrev[-1] != m.group(0):
            sev = 'warning'; msg += f' job.json says {exp}, but the highest revision in the block is {allrev[-1]}: confirm which revision is being reviewed.'
        if 'schematic' not in lab and r['mentions'] and m:
            old = [x for x in r['mentions'] if re.search(r'\d+$', x) and re.search(r'\d+$', x).group(0) != m.group(0)]
            if old: sev = 'warning'; msg += f' It refers to {", ".join(old)} while the schematic under review is {exp}: this document may be out of date.'
        F.append(dict(panels=[p] if p in cfg.J.get('panels', {}) else 'all', severity=sev, category='Markups', rule='revision_block', source='markups', message=msg))
    cfg.dump(dict(looked=looked, hits=hits, revision_blocks=revs, contact_sheets=contact), 'markups.json')
    cfg.dump(F, 'markups_findings.json')
    return looked, hits, contact

if __name__ == '__main__':
    looked, hits, contact = run()
    for x in looked: print(f'{x["doc"]:28s} {x["pages"]:3d} pages  {x["hits"]} hits')
    for h in hits[:40]: print(' ', h['doc'], 'p', h['page'], h['kind'], '|', h['detail'][:110])
    print('contact sheets:', len(contact), '| crops in', cfg.path('markups'))
