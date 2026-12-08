"""Geometric netlist extractor for Zuken E3.series schematic PDFs.

Conventions (reverse-engineered from E3.series exports):
  * wires          : stroke colour pure blue (0,0,1), width 0.07; solid = panel wire, dash [2 8] = field wire
  * wire label     : number (black ~7.2-7.6pt), "AWG nn", colour word; tick mark across the wire
  * signal (pot.)  : '#nnn' text, colour 0x4891ff
  * off-page xref  : green (0x008000) 'sheet.rowCOL' inside a hexagon; black 'DEV:PIN' label next to it
  * terminal       : 9x9 circle (black 0.07 curve); strip tag 'X4' left/above, level label ('1B') rotated
  * bridge/jumper  : thick black line (w 2.23) through terminal circles / distribution-block dots
  * device symbol  : black graphics; tag text (e.g. CB4, K20, DI1, XV-02) near; pin names near wire ends
"""
import pymupdf, re, math, collections

BLUE = (0.0, 0.0, 1.0)
WIRE_COLORS = {'Black', 'White', 'Blue', 'WhiteBlue', 'Green-Yellow', 'Red', 'Brown', 'Orange',
               'Yellow', 'Green', 'Gray', 'Grey', 'Violet', 'Purple', 'Pink', 'BlueWhite', 'WhiteRed',
               'RedWhite', 'Black-White', 'BlackWhite', 'WhiteBlack'}
TAG_RE = re.compile(r'^(?:[A-Z]{1,4}\d{1,3}|[A-Z]{1,3}-\d{2,3}[A-Z]?|[A-Z]{2,4}-\d{2,3}[A-Z]?)$')
XREF_RE = re.compile(r'^\.?\d{1,2}\.\d{1,2}[A-R]$|^\.\d{1,2}[A-R]$')
SIG_COLOR = 0x4891ff
XREF_COLOR = 0x008000
PIN_RED = 0xb62400
COLS = 'ABCDEFGHIJKLMNOPQR'

def zone(x, y, W=1470.28, H=950.69):
    # grid: 18 columns over drawing width ~ (0..1470), 12-13 rows; measured from frame letters
    col = COLS[min(17, max(0, int((x - 6) / 81.2)))]
    row = min(13, max(1, int((y - 13) / 72) + 1))
    return f'{row}{col}'

def dist_pt_seg(px, py, ax, ay, bx, by):
    dx, dy = bx - ax, by - ay
    L = dx * dx + dy * dy
    t = 0.0 if L == 0 else max(0.0, min(1.0, ((px - ax) * dx + (py - ay) * dy) / L))
    return math.hypot(ax + t * dx - px, ay + t * dy - py), t

def center(b):
    return ((b[0] + b[2]) / 2, (b[1] + b[3]) / 2)

def dist_pt_rect(px, py, r):
    dx = max(r[0] - px, 0, px - r[2]); dy = max(r[1] - py, 0, py - r[3])
    return math.hypot(dx, dy)

class UF:
    def __init__(s): s.p = {}
    def f(s, a):
        s.p.setdefault(a, a)
        while s.p[a] != a:
            s.p[a] = s.p[s.p[a]]; a = s.p[a]
        return a
    def u(s, a, b):
        ra, rb = s.f(a), s.f(b)
        if ra != rb: s.p[ra] = rb


def page_prims(pg):
    wires, thick, graphics, circles, dots, cables = [], [], [], [], [], []
    for p in pg.get_drawings():
        col = p.get('color'); w = round(p.get('width') or 0, 2); dash = p.get('dashes') or ''
        fill = p.get('fill')
        r = p['rect']
        if col and abs(col[0]) < 0.01 and abs(col[1] - 0.502) < 0.01 and abs(col[2]) < 0.01:
            for it in p['items']:
                if it[0] == 'l':
                    cables.append((it[1].x, it[1].y, it[2].x, it[2].y, bool(dash and dash.strip() != '[] 0')))
            continue
        if col == BLUE:
            for it in p['items']:
                if it[0] == 'l':
                    wires.append((it[1].x, it[1].y, it[2].x, it[2].y, '2 8' in dash))
            continue
        if col is None and fill is not None:
            # filled shapes: junction dots are small filled black circles
            if fill == (0.0, 0.0, 0.0) and r.width < 8 and r.height < 8:
                dots.append(((r.x0 + r.x1) / 2, (r.y0 + r.y1) / 2))
            continue
        if w >= 2.0:
            for it in p['items']:
                if it[0] == 'l':
                    thick.append((it[1].x, it[1].y, it[2].x, it[2].y))
            continue
        if fill == (0.0, 0.0, 0.0) and r.width < 8 and r.height < 8 and p['type'] in ('f', 'fs'):
            dots.append(((r.x0 + r.x1) / 2, (r.y0 + r.y1) / 2))
            continue
        # page frame / title block / zone strip
        if w >= 0.9 or r.width > 1000 or r.y1 > 905 and r.x0 > 990 or r.x0 < 14 or r.y0 < 13 and r.height < 13 or r.x1 > 1458:
            continue
        kinds = {it[0] for it in p['items']}
        if kinds == {'c'} and 7.5 < r.width < 10.5 and 7.5 < r.height < 10.5:
            circles.append(((r.x0 + r.x1) / 2, (r.y0 + r.y1) / 2, r.width / 2))
        graphics.append((r.x0, r.y0, r.x1, r.y1))
    spans = []
    for b in pg.get_text('dict')['blocks']:
        if b['type'] != 0: continue
        for l in b['lines']:
            for s in l['spans']:
                t = s['text'].strip()
                if t:
                    spans.append(dict(t=t, dir=tuple(round(v) for v in l['dir']), size=round(s['size'], 1),
                                      color=s['color'], bbox=tuple(s['bbox']), c=center(s['bbox'])))
    return wires, thick, graphics, circles, dots, cables, spans


def classify_spans(spans, known_tags):
    out = collections.defaultdict(list)
    for s in spans:
        t = s['t']; b = s['bbox']
        if b[1] > 880 and b[0] > 990: continue           # title block
        if b[0] > 1355 and b[1] > 430: continue           # proprietary notice strip
        if b[1] < 13 or b[0] < 14 or b[2] > 1458: continue  # zone frame
        if s['color'] == SIG_COLOR and t.startswith('#'): out['sig'].append(s); continue
        if s['color'] == XREF_COLOR: out['xref'].append(s); continue
        if s['color'] == PIN_RED: out['red'].append(s); continue
        if re.fullmatch(r'AWG \d+', t): out['awg'].append(s); continue
        if t in WIRE_COLORS: out['wcol'].append(s); continue
        if re.fullmatch(r'\d{1,4}', t) and 6.9 <= s['size'] <= 7.7: out['wnum'].append(s); continue
        if re.fullmatch(r'[A-Z]{1,4}\d{0,3}[A-Z]?\d*:[\w.+\-/]+', t) and s['size'] >= 9.0: out['xlabel'].append(s); continue
        if (t in known_tags and s['size'] >= 9.2) or (TAG_RE.match(t) and (s['size'] >= 9.5 or ('-' in t and s['size'] >= 8.5))):
            s['dev'] = t; s['func'] = None; s['pen'] = 0; out['tag'].append(s); continue
        if re.fullmatch(r'[A-Z]{1,4} \d{2,3}[A-Z]?', t) and s['size'] >= 9.5:
            s['dev'] = t.replace(' ', '-'); s['func'] = None; s['pen'] = 0; s['spaced'] = True; out['tag'].append(s); continue
        m = re.fullmatch(r'([A-Z]{1,4}) (\d{2,3}[A-Z]?) \((SYSTEM [A-Z0-9]+)\)', t)
        if m and s['size'] >= 9.5:   # 'LS 101 (SYSTEM D)': same tag reused in another system, kept apart by func
            s['dev'] = f'{m.group(1)}-{m.group(2)}'; s['func'] = m.group(3); s['pen'] = 0; s['spaced'] = True; out['tag'].append(s); continue
        m = re.match(r'^([A-Z]{1,4}-\d{2,3}[A-Z]?|[A-Z]{1,4}\d{1,3})\s+\(?([A-Z][A-Z0-9 /\-]{1,24})\)?$', t)
        if m and s['size'] >= 8.5:
            s['dev'] = m.group(1); s['func'] = m.group(2); s['pen'] = 12; out['tag'].append(s); continue
        out['text'].append(s)
    return out


def extract_page(pg, pno, known_tags, pn_set):
    wires, thick, graphics, circles, dots, cables, spans = page_prims(pg)
    S = classify_spans(spans, known_tags)
    tol = 0.6
    # ---- wire graph -------------------------------------------------------------
    pts = []
    def key(x, y):
        return (round(x / tol), round(y / tol))
    # split wire segments at T-junction points (endpoints of other segments lying on interior)
    segs = [list(w) + ['wire'] for w in wires if not (abs(w[0] - w[2]) < 0.01 and abs(w[1] - w[3]) < 0.01)]
    segs += [list(c) + ['cable'] for c in cables if not (abs(c[0] - c[2]) < 0.01 and abs(c[1] - c[3]) < 0.01)]
    segs += [list(t) + [False, 'bridge'] for t in thick if not (abs(t[0] - t[2]) < 0.01 and abs(t[1] - t[3]) < 0.01)]
    ends = [(s[0], s[1]) for s in segs] + [(s[2], s[3]) for s in segs]
    split = []
    for s in segs:
        cuts = [0.0, 1.0]
        extra = [(c[0], c[1]) for c in circles] if s[5] == 'bridge' else []
        for (x, y) in ends + dots + extra:
            d, t = dist_pt_seg(x, y, s[0], s[1], s[2], s[3])
            if d < tol and 0.001 < t < 0.999: cuts.append(t)
        cuts = sorted(set(round(c, 5) for c in cuts))
        for a, b in zip(cuts, cuts[1:]):
            split.append((s[0] + (s[2] - s[0]) * a, s[1] + (s[3] - s[1]) * a,
                          s[0] + (s[2] - s[0]) * b, s[1] + (s[3] - s[1]) * b, s[4], s[5]))
    # nodes: snap endpoints
    node_of = {}; node_xy = {}; uf = UF()
    def node(x, y):
        k = key(x, y)
        for dx in (-1, 0, 1):
            for dy in (-1, 0, 1):
                kk = (k[0] + dx, k[1] + dy)
                if kk in node_xy and math.hypot(node_xy[kk][0] - x, node_xy[kk][1] - y) < tol:
                    return kk
        node_xy[k] = (x, y); return k
    edges = []
    for s in split:
        a = node(s[0], s[1]); b = node(s[2], s[3])
        if a == b: continue
        edges.append((a, b, s)); uf.u(a, b)
    deg = collections.Counter()
    adj = collections.defaultdict(list)
    for i, (a, b, s) in enumerate(edges):
        deg[a] += 1; deg[b] += 1; adj[a].append(i); adj[b].append(i)
    # ---- connection anchors ---------------------------------------------------------
    anchors = []  # dict(kind, xy, ...)
    # terminal circles
    for (cx, cy, r) in circles:
        anchors.append(dict(kind='term', xy=(cx, cy), r=r))
    for (x, y) in dots:
        anchors.append(dict(kind='dot', xy=(x, y), r=3.5))
    # ---- graphics clusters (device symbols / hexagons) ---------------------------------
    tags = S['tag']; texts = S['text']; xrefs = S['xref']; xlabels = S['xlabel']; sigs = S['sig']
    gu = UF(); G = graphics
    for i in range(len(G)): gu.f(i)
    grid = collections.defaultdict(list)
    for i, r in enumerate(G):
        for gx in range(int(r[0] // 40), int(r[2] // 40) + 1):
            for gy in range(int(r[1] // 40), int(r[3] // 40) + 1):
                grid[(gx, gy)].append(i)
    def near_graphics(x, y, rad):
        out = set()
        for gx in range(int((x - rad) // 40), int((x + rad) // 40) + 1):
            for gy in range(int((y - rad) // 40), int((y + rad) // 40) + 1):
                for i in grid.get((gx, gy), ()):
                    if dist_pt_rect(x, y, G[i]) <= rad: out.add(i)
        return out
    circ_rects = set()
    for i, r in enumerate(G):
        if 7.5 < r[2]-r[0] < 10.5 and 7.5 < r[3]-r[1] < 10.5: circ_rects.add(i)
    for key_, idxs in grid.items():
        for a in idxs:
            ra = G[a]
            for b in idxs:
                if b <= a: continue
                if a in circ_rects and b in circ_rects: continue
                rb = G[b]
                if ra[0] - 0.8 <= rb[2] and rb[0] - 0.8 <= ra[2] and ra[1] - 0.8 <= rb[3] and rb[1] - 0.8 <= ra[3]:
                    gu.u(a, b)
    clusters = collections.defaultdict(list)
    for i in range(len(G)): clusters[gu.f(i)].append(i)
    cbbox = {c: (min(G[i][0] for i in ix), min(G[i][1] for i in ix), max(G[i][2] for i in ix), max(G[i][3] for i in ix))
             for c, ix in clusters.items()}

    def nearest(cands, x, y, maxd, filt=None):
        best = None
        for s in cands:
            if filt and not filt(s): continue
            d = dist_pt_rect(x, y, s['bbox'])
            if d <= maxd and (best is None or d < best[0]): best = (d, s)
        return best[1] if best else None

    def terminal_identity(cx, cy):
        strip = nearest([t for t in tags if t['pen'] == 0], cx, cy, 32)
        lvl = nearest([t for t in texts if t['dir'] == (0, -1) and re.fullmatch(r'[0-9A-Za-z+\-]{1,8}', t['t'])], cx, cy, 16)
        if lvl is None:
            lvl = nearest([t for t in texts if re.fullmatch(r'[0-9A-Za-z+\-]{1,6}', t['t']) and t['t'] not in pn_set], cx, cy, 13)
        return strip, lvl

    def classify_node(n):
        x, y = node_xy[n]
        for a in anchors:
            if a['kind'] == 'term' and math.hypot(a['xy'][0] - x, a['xy'][1] - y) <= a['r'] + 1.2:
                return ('term', a)
        for a in anchors:
            if a['kind'] == 'dot' and math.hypot(a['xy'][0] - x, a['xy'][1] - y) <= 4.0:
                return ('dot', a)
        gi = near_graphics(x, y, 2.5)
        cl = {gu.f(i) for i in gi if i not in circ_rects}
        if cl:
            c = max(cl, key=lambda c: (cbbox[c][2] - cbbox[c][0]) * (cbbox[c][3] - cbbox[c][1]))
            return ('dev', cbbox[c])
        return None

    att = {n: classify_node(n) for n in node_xy}
    stop = {n for n in node_xy if deg[n] != 2 or att[n] is not None}

    pins = {}
    for n in node_xy:
        if n not in stop: continue
        a = att[n]
        if a is None and deg[n] != 1: continue      # plain wire junction
        x, y = node_xy[n]
        pin = dict(xy=(round(x, 1), round(y, 1)), zone=zone(x, y))
        if a and a[0] == 'term':
            strip, lvl = terminal_identity(*a[1]['xy'])
            pin.update(kind='terminal', device=strip['dev'] if strip else None, pin=lvl['t'] if lvl else None,
                       anchor=a[1]['xy']); pins[n] = pin; continue
        box = a[1] if a and a[0] == 'dev' else None
        # off-page connector: green xref inside touching cluster, or near a dangling end
        xr = None
        if box:
            xr = next((s for s in xrefs if box[0]-2 <= s['c'][0] <= box[2]+2 and box[1]-2 <= s['c'][1] <= box[3]+2), None)
            if xr and (box[2]-box[0]) > 60: xr = None
        elif deg[n] == 1 and not (a and a[0] == 'dot'):
            xr = nearest(xrefs, x, y, 34)
        if xr:
            hx, hy = xr['c']
            lab = nearest(xlabels, hx, hy, 42)
            sg = nearest(sigs, hx, hy, 42)
            xt = xr['t'].lstrip('.')
            if not re.match(r'^\d+\.', xt):                    # same-sheet reference ('9D')
                xt = f'{pno + 1}.{xt}'
            pin.update(kind='offpage', xref=xt, remote=lab['t'] if lab else None, hex_zone=zone(hx, hy),
                       sig=sg['t'] if sg else None); pins[n] = pin; continue
        if a and a[0] == 'dot':
            letter = nearest([t for t in texts if re.fullmatch(r'[a-z]', t['t'])], a[1]['xy'][0], a[1]['xy'][1], 12)
            if letter is None:
                continue                                   # plain junction dot on a wire/jumper
            box = (a[1]['xy'][0] - 8, a[1]['xy'][1] - 8, a[1]['xy'][0] + 8, a[1]['xy'][1] + 8)
        tag = None
        if box:
            best = None
            for t in tags:
                dd = dist_pt_rect(t['c'][0], t['c'][1], box) + t['pen']
                if dd <= (45 if t['pen'] == 0 else 95) and (best is None or dd < best[0]): best = (dd, t)
            tag = best[1] if best else None
            # A caption that is not a device tag ('ATS FAULT') drawn closer to the symbol than the
            # best tag names this symbol; otherwise the next symbol's tag ('LS 102') is borrowed.
            if tag is not None:
                caps = [t for t in texts if t['size'] >= 9.5 and re.fullmatch(r'[A-Z]{2,}(?: [A-Z0-9]{2,}){1,2}', t['t'])
                        and t['t'] not in pn_set]
                cap = min(caps, key=lambda t: dist_pt_rect(t['c'][0], t['c'][1], box), default=None)
                if cap is not None and dist_pt_rect(cap['c'][0], cap['c'][1], box) < best[0] - 4:
                    tag = None
                    pin['caption'] = cap['t']
        if tag is None and 'caption' not in pin:
            tag = nearest(tags, x, y, 60)
        desc = pin.pop('caption', None)
        if desc: pin['captioned'] = True
        if tag is None and desc is None:
            d_ = nearest([t for t in texts if re.fullmatch(r'[A-Z][A-Z]+(?: [A-Z][A-Z0-9]+){0,2}', t['t']) and t['size'] >= 8.4
                          and t['t'] not in ('NEU', 'GND', 'CW', 'CCW', 'COM', 'NO', 'NC', 'WHT', 'BLK', 'BRN', 'GRN', 'RED', 'BLU', 'YEL', 'PE')], x, y, 80)
            desc = d_['t'] if d_ else None
        pfilt = lambda s: len(s['t']) <= 12 and s['t'] not in pn_set and not re.fullmatch(r'\d{6,}|\d+(\.\d+)?A|Rack:|Slot:', s['t'])
        pname = nearest(texts, x, y, 14, filt=pfilt)
        if pname is None and box and (box[2] - box[0]) < 70 and (box[3] - box[1]) < 60:
            inb = [s for s in texts if pfilt(s) and box[0] - 4 <= s['c'][0] <= box[2] + 4 and box[1] - 4 <= s['c'][1] <= box[3] + 16]
            pname = min(inb, key=lambda s: math.hypot(s['c'][0] - x, s['c'][1] - y)) if inb else None
        if pname is None:
            row = [s for s in texts if pfilt(s) and abs(s['c'][1] - y) < 5 and dist_pt_rect(x, y, s['bbox']) < 34 and len(s['t']) <= 8]
            pname = min(row, key=lambda s: dist_pt_rect(x, y, s['bbox'])) if row else None
        tiny = box is not None and (box[2] - box[0]) < 10 and (box[3] - box[1]) < 10
        if (tag is None or tiny) and (pname is None or pname['t'] in ('L1', 'L2', 'L3', 'N', 'G', 'PE')):
            sc = [t for t in texts if t['t'] in ('L1', 'L2', 'L3', 'N', 'G', 'PE') and t['c'][1] > y - 6 and dist_pt_rect(x, y, t['bbox']) < 40]
            sup = min(sc, key=lambda t: dist_pt_rect(x, y, t['bbox'])) if sc else None
            if sup is not None and x < 200:
                pin.update(kind='device', device='SUPPLY', func='incoming feed', pin=sup['t'], box=None)
                sg = nearest(sigs, x, y, 30)
                if sg: pin['sig'] = sg['t']
                pins[n] = pin; continue
        if pname is not None and re.fullmatch(r'Wires:SH\d+', pname['t']):
            pin.update(kind='shield', device=pname['t'].split(':')[1], func='cable shield', pin='drain',
                       box=[round(v, 1) for v in box] if box else None)
            pins[n] = pin; continue
        chan = None
        if tag and re.match(r'^(DI|DO|AI|AO)\d+$', tag['dev']) and box:
            cands = [t for t in tags + texts if abs(t['c'][1] - y) <= 9 and t['size'] >= 9.5 and
                     ((0 < t['bbox'][0] - box[2] < 40) or (0 < box[0] - t['bbox'][2] < 70)) and t is not pname]
            if cands:
                cc = min(cands, key=lambda t: abs(t['c'][1] - y))
                chan = cc['t']
                below = [t for t in tags + texts if 9 < t['c'][1] - cc['c'][1] < 20 and abs(t['bbox'][0] - cc['bbox'][0]) < 4
                         and re.fullmatch(r'[A-Z][A-Z ]+', t['t'])]
                if below: chan += ' ' + below[0]['t']
        alts = sorted({re.sub(r'\s+', ' ', t['t']) for t in texts if pfilt(t) and dist_pt_rect(x, y, t['bbox']) <= 16 and len(t['t']) <= 8})
        if tag and re.match(r'^(DI|DO|AI|AO)\d+$', tag['dev']):
            num = [t for t in texts if re.fullmatch(r'\d{1,2}', t['t']) and 0 < t['c'][1] - y < 24 and abs(t['c'][0] - x) < 26]
            if num: alts = sorted(set(alts) | {min(num, key=lambda t: t['c'][1] - y)['t']})
        if pname is not None:
            pname = dict(pname, t=re.sub(r'\s+', ' ', pname['t']))
        pin.update(kind='device' if not (a and a[0] == 'dot') else 'block', channel_label=chan, alt=[t for t in alts if not pname or t != pname['t']],
                   device=tag['dev'] if tag else (desc or None), func=tag.get('func') if tag else None,
                   pin=pname['t'] if pname else None, box=[round(v, 1) for v in box] if box else None)
        pins[n] = pin

    # ---- wires: label -> path between stop nodes --------------------------------------
    def seg_dist(x, y, s):
        return dist_pt_seg(x, y, s[0], s[1], s[2], s[3])[0]
    wire_recs = []
    used_edges = set()
    def walk(start_edge):
        a, b, s = edges[start_edge]
        path = {start_edge}; ends = []
        for n0 in (a, b):
            n, e = n0, start_edge
            while n not in stop:
                nxt = [i for i in adj[n] if i != e and edges[i][2][5] == 'wire']
                if not nxt: break
                e = nxt[0]; path.add(e)
                ea, eb, _ = edges[e]
                n = eb if ea == n else ea
            ends.append(n)
        return ends, path
    numbers = S['wnum']
    for lab in numbers:
        x, y = lab['c'][0], lab['bbox'][3] + 1
        best = None
        for i, (a, b, s) in enumerate(edges):
            if s[5] != 'wire': continue
            d = seg_dist(x, y, s)
            if best is None or d < best[0]: best = (d, i)
        if not best or best[0] > 9: continue
        ends, path = walk(best[1])
        used_edges |= path
        dashed = any(edges[i][2][4] for i in path)
        awg = nearest(S['awg'], lab['c'][0], lab['c'][1], 30)
        wc = nearest(S['wcol'], lab['c'][0], lab['c'][1], 30)
        wire_recs.append(dict(number=lab['t'], gauge=awg['t'] if awg else None, color=wc['t'] if wc else None,
                              field=dashed, ends=ends, edges=sorted(path), zone=zone(*lab['c'])))
    # ---- network cables (green) ----------------------------------------------------------
    cable_recs = []
    cuf = UF()
    for i, (a, b, s) in enumerate(edges):
        if s[5] == 'cable': cuf.u(a, b)
    groups = collections.defaultdict(set)
    for i, (a, b, s) in enumerate(edges):
        if s[5] == 'cable': groups[cuf.f(a)].update((a, b))
    for g, nodes in groups.items():
        ends_ = [n for n in nodes if n in pins]
        xs = [node_xy[n] for n in nodes]
        mx = sum(p[0] for p in xs) / len(xs); my = sum(p[1] for p in xs) / len(xs)
        dashed = any(s[4] for a, b, s in edges if s[5] == 'cable' and cuf.f(a) == g)
        cid = nearest([t for t in tags if re.fullmatch(r'C\d+', t['dev'])], mx, my, 30)
        cpn = nearest([t for t in texts if t['t'] in pn_set], mx, my, 30)
        cable_recs.append(dict(id=cid['dev'] if cid else None, pn=cpn['t'] if cpn else None, field=dashed,
                               ends=ends_, zone=zone(mx, my)))
    # signals on wires
    sig_on = []
    for sg in sigs:
        x, y = sg['c']
        best = None
        for i, (a, b, s) in enumerate(edges):
            d = seg_dist(x, y, s)
            if best is None or d < best[0]: best = (d, i)
        if best and best[0] < 14:
            sig_on.append((sg['t'], uf.f(edges[best[1]][0])))
    # thick bridges: connect anchors (terminal circles, dots) lying on them
    bridges = []
    for (x1, y1, x2, y2) in thick:
        on = []
        for a in anchors:
            d, t = dist_pt_seg(a['xy'][0], a['xy'][1], x1, y1, x2, y2)
            if d <= a['r'] + 1.0: on.append(a['xy'])
        bridges.append(dict(line=(round(x1, 1), round(y1, 1), round(x2, 1), round(y2, 1)), anchors=on))
    # anchor identity for bridges (terminals): resolve to pin names
    anchor_id = {}
    for a in anchors:
        if a['kind'] == 'term':
            strip, lvl = terminal_identity(*a['xy'])
            anchor_id[a['xy']] = ('terminal', strip['t'] if strip else None, lvl['t'] if lvl else None)
        else:
            anchor_id[a['xy']] = ('dot', None, None)
    # node -> component
    comp = {n: uf.f(n) for n in node_xy}
    return dict(page=pno + 1, pins={str(k): v for k, v in pins.items()}, wires=wire_recs, cables=[dict(c, ends=[str(e) for e in c['ends']]) for c in cable_recs],
                comp={str(k): str(v) for k, v in comp.items()}, sig_on=[(s, str(c)) for s, c in sig_on],
                bridges=bridges, anchors=[dict(kind=a['kind'], xy=a['xy'], id=anchor_id[a['xy']]) for a in anchors],
                n_edges=len(edges), edges=[(str(a), str(b), s[5], s[4]) for a, b, s in edges], n_unlabeled=len(set(range(len(edges))) - used_edges),
                unlabeled=[edges[i][2] for i in set(range(len(edges))) - used_edges],
                node_comp={str(k): str(uf.f(k)) for k in node_xy}, endpoints=[str(n) for n in pins],
                tags=[(t['t'], [round(v) for v in t['c']]) for t in tags])
