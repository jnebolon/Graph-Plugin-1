"""Board graphs and BOMs from Altium schematic sheets (.SchDoc).

    python altium.py [--job <folder>] [board ...]       (default: every board in job.json "boards")

For each board, reads its .SchDoc files and writes <work>/<board>_graph.json in the same format as a
panel graph (build.py), plus <board>_bom.json (the BOM rows in parse_bom's schema). A board graph has
no numbered wires: wires, jumpers and cables are empty and connectivity lives in nets as REF:pin sets.

A .SchDoc file is an OLE container; its FileHeader stream holds one text record per object
(|RECORD=n|KEY=value|...). Records used: 1 component, 2 pin, 17 power port, 18 port, 15 sheet symbol,
16 sheet entry, 33 sheet file name, 25 net label, 27 wire, 29 junction, 34 designator, 41 parameter.

Connection rules (Altium's, as far as these records show them):
  - A pin's electrical end is its location plus its length along its rotation (PINCONGLOMERATE & 3).
  - A pin joins a wire only at a wire vertex; pins at the same point join each other.
  - A wire end (or junction) lying on another wire segment joins that segment.
  - Net labels and ports join at their point (ports at both ends); power ports join across all sheets.
  - A net label joins the same-named power port: on its own sheet in every scope (Altium does this; a
    PCB update shows it), on any sheet under global scope. A label named like a power port that has no
    such port on its sheet stays separate and is reported (issue "label_named_like_power_port").
  - Net identifier scope, as Altium's "Automatic" (override per board with "net_scope"): with sheet
    entries, hierarchical (labels and ports stay on their sheet; a sheet entry joins the same-named port,
    case-insensitively, in the sheet its symbol names); else flat (same-named ports join across sheets);
    else global (same-named net labels join across sheets too).
  - Graphical components (kind 2) are drawings, not parts: no pins, no BOM line.
Net name (the net's "signals" entry): a power port name, else a net label, else a port or sheet-entry
name, else an Altium-style default Net<REF>_<pin>. When several names of the same kind meet on one net,
the alphabetically first is used. Altium's own choice can differ where its project options change the
priority, so names are informative; connectivity is what the cross-check compares.

Multichannel design: a sheet placed by two or more sheet symbols is read once per symbol (a channel).
Channels are numbered in the natural order of their sheet symbols' names; each channel's parts get the
project's channel designator format (.PrjPcb ChannelDesignatorFormatString, default
$Component$ChannelAlpha: C1 -> C1A, C1B ...), and its labels, ports and sheet entries stay in that channel.
A sheet placed once keeps its designators.

Not handled, reported as issues "unsupported_feature" with the graph marked incomplete: buses and bus
entries, signal harnesses, Repeat() sheet symbols, a repeated sheet that itself holds sheet symbols,
hidden pins. A sheet entry with no matching port (issue "sheet_entry_unlinked") also marks the graph
incomplete.
"""
import collections, csv, glob, json, os, re, struct, sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import olefile          # vendored in scripts/olefile (BSD licence, see olefile/LICENSE.txt)

DEFAULT_DNI = r'\b(DNI|DNP|DNF|NOT FITTED|NO POP)\b'
KIND = {'0': 'standard', '1': 'mechanical', '2': 'graphical', '3': 'net tie (in BOM)', '4': 'net tie (no BOM)',
        '5': 'standard (no BOM)', '6': 'jumper'}
NO_BOM_KINDS = {'2', '4', '5'}
UNSUPPORTED = {'26': 'bus', '37': 'bus entry', '215': 'harness connector', '216': 'harness entry',
               '217': 'harness type', '218': 'signal harness'}
CATEGORIES = [('PCB', 'board'), ('LED', 'led'), ('FID', 'fiducial'), ('TP', 'test_point'), ('FB', 'ferrite'),
              ('CR', 'diode'), ('BT', 'battery'), ('B', 'battery'),
              ('SW', 'switch'), ('MH', 'mounting_hole'), ('R', 'resistor'), ('C', 'capacitor'), ('L', 'inductor'),
              ('D', 'diode'), ('Q', 'transistor'), ('U', 'ic'), ('IC', 'ic'), ('J', 'connector'), ('P', 'connector'),
              ('X', 'crystal'), ('Y', 'crystal'), ('F', 'fuse'), ('K', 'relay'), ('T', 'transformer'), ('H', 'mounting_hole')]


# ---------------- records ----------------------------------------------------------------------------

def records(path):
    """Text records of a .SchDoc FileHeader stream, as dicts with upper-case keys. Index 0 is the
    header; OWNERINDEX values count from index 1 (the first object)."""
    with olefile.OleFileIO(path) as o:
        data = o.openstream('FileHeader').read()
    i, out = 0, []
    while i + 4 <= len(data):
        n = struct.unpack('<I', data[i:i + 4])[0]; ln, typ = n & 0xFFFFFF, n >> 24; i += 4
        raw = data[i:i + ln]; i += ln
        if typ != 0: continue                       # binary records (embedded images) carry no connectivity
        rec = {}
        for kv in raw.rstrip(b'\0').decode('latin-1').split('|'):
            if '=' in kv:
                k, v = kv.split('=', 1); rec[k.upper()] = v
        out.append(rec)
    return out


def _num(r, k):
    """A coordinate as one exact integer in 1/100000 units (whole part and its _FRAC), so points that
    coincide in Altium compare equal here; floats would not always."""
    return int(float(r.get(k, 0) or 0)) * 100000 + int(float(r.get(k + '_FRAC', 0) or 0))


def _natural(s):
    return [int(t) if t.isdigit() else t for t in re.split(r'(\d+)', s)]


def category(ref):
    m = re.match(r'[A-Za-z]+', ref or '')
    p = m.group(0).upper() if m else ''
    for pre, cat in CATEGORIES:
        if p == pre: return cat
    return 'other'


class _UF:
    def __init__(self): self.p = {}
    def find(self, x):
        self.p.setdefault(x, x)
        while self.p[x] != x:
            self.p[x] = self.p[self.p[x]]; x = self.p[x]
        return x
    def union(self, a, b): self.p[self.find(a)] = self.find(b)


def _on_segment(p, a, b):
    (x, y), (x1, y1), (x2, y2) = p, a, b
    if (x2 - x1) * (y - y1) != (y2 - y1) * (x - x1): return False       # integer coordinates: exact
    return min(x1, x2) <= x <= max(x1, x2) and min(y1, y2) <= y <= max(y1, y2)


def net_scope(recs):
    """Altium's "Automatic" net identifier scope: hierarchical when sheet entries exist (ports join only
    through them, labels stay on their sheet); else flat when ports exist (same-named ports join across
    sheets, labels stay on their sheet); else global (same-named labels join across sheets)."""
    types = {r.get('RECORD') for R in recs.values() for r in R}
    return 'hierarchical' if '16' in types else 'flat' if '18' in types else 'global'


# ---------------- multichannel ------------------------------------------------------------------------------

DEFAULT_CHANNEL_FORMAT = '$Component$ChannelAlpha'


def _alpha(i):
    """0 -> A, 25 -> Z, 26 -> AA (Altium's ChannelAlpha)."""
    out = ''
    i += 1
    while i:
        i, r = divmod(i - 1, 26)
        out = chr(65 + r) + out
    return out


def channel_format(prjpcb):
    """The project's ChannelDesignatorFormatString, or the default."""
    try:
        for line in open(prjpcb, encoding='latin-1'):
            if line.startswith('ChannelDesignatorFormatString='):
                return line.split('=', 1)[1].strip() or DEFAULT_CHANNEL_FORMAT
    except (OSError, TypeError):
        pass
    return DEFAULT_CHANNEL_FORMAT


def channel_ref(ref, chan, fmt=None):
    """A part's designator in channel chan (None: a sheet placed once, designator unchanged).
    chan = (index from 0, sheet symbol name)."""
    if chan is None:
        return ref
    i, room = chan
    out = (fmt or DEFAULT_CHANNEL_FORMAT)
    for tok, val in (('$ChannelAlpha', _alpha(i)), ('$ChannelIndex', str(i + 1)), ('$ChannelPrefix', room),
                     ('$RoomName', room), ('$Component', ref)):
        out = out.replace(tok, val)
    return out


def _symbols(R):
    """Sheet symbols of one sheet: [(record index, symbol name, file name)]."""
    out = []
    for i, r in enumerate(R):
        if r.get('RECORD') != '15':
            continue
        me = i - 1
        fname = next((q.get('TEXT') for q in R if q.get('RECORD') == '33' and q.get('OWNERINDEX') == str(me)), None)
        sname = next((q.get('TEXT') for q in R if q.get('RECORD') == '32' and q.get('OWNERINDEX') == str(me)), '') or ''
        out.append((me, sname, fname))
    return out


def channels(recs):
    """Instances to read: [(file, chan)] where chan is None for a sheet placed once, else (index, symbol name);
    and {(parent file, symbol index): chan} for the sheet symbol that places each channel."""
    by_base = {os.path.basename(fn).lower(): fn for fn in recs}
    users = collections.defaultdict(list)                 # child file -> [(symbol name, parent file, symbol index)]
    for fn, R in recs.items():
        for me, sname, fname in _symbols(R):
            if not fname or re.match(r'\s*repeat\s*\(', sname, re.I):
                continue
            child = by_base.get(os.path.basename(fname.replace('\\', '/')).lower())
            if child:
                users[child].append((sname, fn, me))
    inst, placed = [], {}
    for fn in recs:
        us = users.get(fn, [])
        if len(us) < 2:
            inst.append((fn, None))
            continue
        for i, (sname, parent, me) in enumerate(sorted(us, key=lambda u: (_natural(u[0].lower()), u[1], u[2]))):
            inst.append((fn, (i, sname)))
            placed[(parent, me)] = (i, sname)
    return inst, placed


# ---------------- sheets -> components, pins, nets ------------------------------------------------------

def read_board(files, scope=None, chan_fmt=None):
    """Parse every sheet. Returns (components, pins, nets, issues, scope): components by designator, pins
    as (ref, pin) -> name, nets as dicts(pins, names), issues, and the net identifier scope used
    (scope=None: Altium's Automatic rule, see net_scope). A sheet placed by several sheet symbols is read
    once per channel (see the module notes); chan_fmt is the project's channel designator format."""
    uf = _UF(); comps = {}; pin_names = {}; names = collections.defaultdict(set)
    child_ports = {}; entries = []; issues = []; spelled = {}; sheet_power = collections.defaultdict(set)
    recs = {fn: records(fn) for fn in files}
    scope = scope or net_scope(recs)
    instances, placed = channels(recs)
    multi = {fn for fn, ch in instances if ch is not None}
    for fn, chan in instances:
        base = os.path.basename(fn)
        sh = base if chan is None else f'{base}#{_alpha(chan[0])}'     # key of this channel's local objects
        R = recs[fn]
        if chan is not None and chan[0] == 0 and _symbols(R):
            issues.append(dict(type='unsupported_feature', feature='repeated sheet holding sheet symbols', sheet=base))
        byidx = {i - 1: r for i, r in enumerate(R)}             # OWNERINDEX counts from the first object
        des = {r.get('OWNERINDEX'): r.get('TEXT') for r in R if r.get('RECORD') == '34'}
        params = collections.defaultdict(dict); hidden = collections.defaultdict(set)
        for r in R:
            if r.get('RECORD') == '41' and 'OWNERINDEX' in r:
                params[r['OWNERINDEX']].setdefault(r.get('NAME'), r.get('TEXT'))
                if r.get('ISHIDDEN') == 'T':
                    hidden[r['OWNERINDEX']].add(r.get('NAME'))
        # unsupported features -------------------------------------------------------------------------
        for t, what in UNSUPPORTED.items():
            n = sum(1 for r in R if r.get('RECORD') == t)
            if n and (chan is None or chan[0] == 0): issues.append(dict(type='unsupported_feature', feature=what, sheet=base, count=n))
        # components ---------------------------------------------------------------------------------------
        live = {}
        for i, r in byidx.items():
            if r.get('RECORD') != '1': continue
            ref = (des.get(str(i)) or '').strip()
            kind = r.get('COMPONENTKINDVERSION2') or r.get('COMPONENTKIND') or '0'
            if not ref: continue
            ref = channel_ref(ref.lstrip('!'), chan, chan_fmt)
            if kind != '2': live[i] = (r, ref)                      # graphical: a drawing, no pins or nets
            c = comps.setdefault(ref, dict(ref=ref, sheets=set(), kind=kind, params={}, rec=r))
            c['sheets'].add(base)
            for k, v in params[str(i)].items(): c['params'].setdefault(k, v)
            c.setdefault('hidden', set()).update(hidden[str(i)])
        # wires --------------------------------------------------------------------------------------------
        segs = []
        for r in R:
            if r.get('RECORD') == '27':
                P = [(_num(r, f'X{k}'), _num(r, f'Y{k}')) for k in range(1, int(r.get('LOCATIONCOUNT', 0)) + 1)]
                for a, b in zip(P, P[1:]):
                    segs.append((a, b)); uf.union((sh, 'seg', a, b), (sh, 'seg', P[0], P[1]))

        def attach(pt, key):
            hit = False
            for a, b in segs:
                if _on_segment(pt, a, b): uf.union(key, (sh, 'seg', a, b)); hit = True
            return hit
        for a, b in segs:
            for p in (a, b): attach(p, (sh, 'seg', a, b))
        for r in R:
            if r.get('RECORD') == '29': attach((_num(r, 'LOCATION.X'), _num(r, 'LOCATION.Y')), (sh, 'junction', id(r)))
        # pins -----------------------------------------------------------------------------------------
        points = []
        hidden = 0
        for r in R:
            if r.get('RECORD') != '2': continue
            own = live.get(int(r.get('OWNERINDEX', -2)))
            if own is None: continue
            c, ref = own
            if (r.get('OWNERPARTID') or '0') not in ('-1', '0', c.get('CURRENTPARTID')): continue   # 0 (or absent, Altium's default): Part Zero, shared by all parts
            if (r.get('OWNERPARTDISPLAYMODE') or '0') != (c.get('DISPLAYMODE') or '0'): continue
            cong = int(r.get('PINCONGLOMERATE', 0) or 0)
            if cong & 0x04 or r.get('HIDDENNETNAME'): hidden += 1
            x, y, L = _num(r, 'LOCATION.X'), _num(r, 'LOCATION.Y'), _num(r, 'PINLENGTH')
            dx, dy = {0: (1, 0), 1: (0, 1), 2: (-1, 0), 3: (0, -1)}[cong & 3]
            p = (x + dx * L, y + dy * L)
            key = ('pin', ref.lstrip('!'), r.get('DESIGNATOR'))
            pin_names[key[1:]] = r.get('NAME') or ''
            uf.find(key)
            for a, b in segs:
                if p == a or p == b: uf.union(key, (sh, 'seg', a, b))
            points.append((p, key))
        if hidden and (chan is None or chan[0] == 0): issues.append(dict(type='unsupported_feature', feature='hidden pin', sheet=base, count=hidden))
        for i, (p, k) in enumerate(points):
            for q, k2 in points[i + 1:]:
                if p == q: uf.union(k, k2)
        # labels, power ports, ports, sheet entries --------------------------------------------------------
        for r in R:
            t = r.get('RECORD')
            if t in ('25', '17'):
                p = (_num(r, 'LOCATION.X'), _num(r, 'LOCATION.Y')); nm = r.get('TEXT') or ''
                key = ((('label', nm) if scope == 'global' else (sh, 'label', nm)) if t == '25' else ('power', nm))
                uf.find(key); attach(p, key)
                for q, k in points:
                    if q == p: uf.union(key, k)
                names[key].add(('power' if t == '17' else 'label', nm))
                if t == '17': sheet_power[sh].add(nm)
            elif t == '18':
                x, y, w = _num(r, 'LOCATION.X'), _num(r, 'LOCATION.Y'), _num(r, 'WIDTH')
                ends = [(x, y), (x + w, y)] if int(r.get('STYLE', 0) or 0) in (0, 1, 2, 3) else [(x, y), (x, y + w)]
                nm = r.get('NAME') or ''
                key = ('port', nm.lower()) if scope in ('flat', 'global') else (sh, 'port', nm.lower())
                uf.find(key)
                for p in ends:
                    attach(p, key)
                    for q, k in points:
                        if q == p: uf.union(key, k)
                child_ports[(sh.lower(), nm.lower())] = key; names[key].add(('port', nm))
            elif t == '15':
                me = next((i for i, q in byidx.items() if q is r), None)
                fname = next((q.get('TEXT') for q in R if q.get('RECORD') == '33' and q.get('OWNERINDEX') == str(me)), None)
                sname = next((q.get('TEXT') for q in R if q.get('RECORD') == '32' and q.get('OWNERINDEX') == str(me)), '') or ''
                child_chan = placed.get((fn, me))
                child_key = os.path.basename((fname or '').replace('\\', '/'))
                if child_chan is not None: child_key = f'{child_key}#{_alpha(child_chan[0])}'
                if re.match(r'\s*repeat\s*\(', sname, re.I):
                    issues.append(dict(type='unsupported_feature', feature='multichannel sheet symbol', sheet=base, symbol=sname))
                x, y, W, H = _num(r, 'LOCATION.X'), _num(r, 'LOCATION.Y'), _num(r, 'XSIZE'), _num(r, 'YSIZE')
                for e in (q for q in R if q.get('RECORD') == '16' and q.get('OWNERINDEX') == str(me)):
                    # DISTANCEFROMTOP is in units of 10; its FRAC1 part is in millionths of that unit
                    d = int(float(e.get('DISTANCEFROMTOP', 0) or 0)) * 1000000 + int(float(e.get('DISTANCEFROMTOP_FRAC1', 0) or 0))
                    side = int(e.get('SIDE', 0) or 0)
                    p = {0: (x, y - d), 1: (x + W, y - d), 2: (x + d, y), 3: (x + d, y - H)}.get(side, (x, y - d))
                    key = (sh, 'entry', me, e.get('NAME'))
                    uf.find(key); attach(p, key)
                    for q, k in points:
                        if q == p: uf.union(key, k)
                    entries.append((child_key, e.get('NAME'), key)); names[key].add(('entry', e.get('NAME')))
    if scope == 'global':                   # global names: a net label joins the same-named power port
        for k in [k for k in names if k[0] == 'label']:
            if ('power', k[1]) in names: uf.union(k, ('power', k[1]))
    else:                                   # a sheet's net label joins a same-named power port on that sheet
        for k in [k for k in names if len(k) == 3 and k[1] == 'label']:
            if k[2] in sheet_power[k[0]]:
                uf.union(k, ('power', k[2]))
            elif ('power', k[2]) in names:
                issues.append(dict(type='label_named_like_power_port', sheet=k[0].split('#')[0], feature=f'net label "{k[2]}"',
                                   note='a net label named like a power port, with no such power port on its sheet; '
                                        'read as a separate net. Check the layout or Altium compile for this net'))
    for child, nm, key in entries:          # child: the placed sheet's file name, '#<channel>' when repeated
        k = child_ports.get(((child or '').lower(), (nm or '').lower()))
        if k: uf.union(key, k)
        else: issues.append(dict(type='sheet_entry_unlinked', sheet=child, entry=nm,
                                 note='no same-named port in that sheet, or the sheet is not in "schdoc"; this connection is missing'))
    groups = collections.defaultdict(lambda: dict(pins=set(), names=set(), wired=False))
    for key in list(uf.p):
        root = uf.find(key)
        if key[0] == 'pin': groups[root]['pins'].add(key[1:])
        if key in names: groups[root]['names'] |= names[key]
        else: groups[root]['wired'] = True       # a wire, label, port or sheet entry: a lone pin here is a net
    nets = [g for g in groups.values() if g['pins']]
    return comps, pin_names, nets, issues, scope


def net_name(names, pins):
    for kind in ('power', 'label', 'port', 'entry'):
        got = sorted(n for k, n in names if k == kind and n)
        if got: return got[0]
    ref, pin = sorted(pins, key=lambda rp: (_natural(rp[0]), _natural(rp[1] or '')))[0]
    return f'Net{ref}_{pin}'


# ---------------- BOM ----------------------------------------------------------------------------------

def board_bom(comps, dni=DEFAULT_DNI):
    """(rows, excluded): rows in parse_bom's schema, one per part number; excluded lists left-off parts."""
    lines, excluded = collections.OrderedDict(), []
    for ref in sorted(comps, key=_natural):
        c = comps[ref]; p = c['params']; r = c['rec']
        pn = (p.get('Manufacturer Part Number') or '').strip().lstrip("'")   # '885012205037: a pasted Excel text mark
        why = None
        if re.search(dni, p.get('Comment') or '', re.I) and 'Comment' not in c.get('hidden', ()):
            why = 'do not install (Comment)'                 # a hidden Comment is not on the print: read as fitted
        elif c['kind'] in NO_BOM_KINDS: why = f"component kind: {KIND.get(c['kind'], c['kind'])}"
        elif not pn: why = 'no Manufacturer Part Number parameter'
        if why:
            excluded.append(dict(ref=ref, pn=pn or r.get('DESIGNITEMID') or '', reason=why)); continue
        e = lines.setdefault(pn, dict(pn=pn, desc=r.get('COMPONENTDESCRIPTION') or '', sup=p.get('Manufacturer') or '',
                                      supplier_pn=p.get('Supplier Part Number 1') or p.get('Supplier Part Number') or '',
                                      designations=[]))
        e['designations'].append(ref)
    rows = []
    for i, e in enumerate(sorted(lines.values(), key=lambda e: _natural(e['designations'][0])), 1):
        rows.append(dict(pos=str(i), qty=str(len(e['designations'])), pn=e['pn'], desc=e['desc'], sup=e['sup'],
                         des=', '.join(e['designations']), designations=e['designations'], supplier_pn=e['supplier_pn']))
    return rows, excluded


# ---------------- exported netlists (cross-check) -----------------------------------------------------------

def read_netlist(path):
    """{net name: set of 'REF:pin'} from an Altium .NET export: ACCEL ASCII, Protel 2 ({I ... {CN ...}})
    or classic Protel ([ component ] blocks, then ( net ) blocks of REF-pin lines). {} if not recognised."""
    t = open(path, encoding='latin-1').read(); out = {}
    if t.lstrip().startswith('ACCEL_ASCII') or '(net "' in t:
        # a backslash in an ACCEL net name is Altium's overbar mark (F\T\D\I\_\R\E\S\E\T\), not an escape:
        # the name ends at the next quote
        for m in re.finditer(r'\(net\s+"([^"]*)"(.*?)(?=\(net\s+"|\Z)', t, re.S):
            out[m.group(1)] = {f'{a}:{b}' for a, b in re.findall(r'\(node\s+"([^"]*)"\s+"([^"]*)"\)', m.group(2))}
        return out
    if re.search(r'(?m)^\s*\[\s*$', t) and not re.search(r'(?m)^\s*\{I\s', t):
        for m in re.finditer(r'(?ms)^\s*\(\s*\n(.*?)^\s*\)\s*$', t):     # ( / net name / REF-pin ... / )
            lines = [x.strip() for x in m.group(1).splitlines() if x.strip()]
            if not lines: continue
            pins = {f'{a}:{b}' for a, _, b in (x.rpartition('-') for x in lines[1:]) if a}
            if pins: out[lines[0]] = pins
        return out
    ref = None; in_cn = False
    for line in t.splitlines():                       # Protel: {I <footprint> <ref> {CN <pin> <net name> ... } }
        s = line.strip()
        m = re.match(r'\{I\s+.*\s(\S+)\s*$', s)        # footprint names may contain spaces; the designator is last
        if m: ref = m.group(1); continue
        if s.startswith('{CN'): in_cn = True; continue
        if s.startswith('}'): in_cn = False; continue
        if ref and in_cn:
            m = re.match(r'(\S+)\s+(.+?)\s*$', s)      # net names may contain spaces
            if m: out.setdefault(m.group(2), set()).add(f'{ref}:{m.group(1)}')
    return out


def netlist_mismatch(graph_nets, ref_nets):
    """Every net (2+ pins on either side) whose pin set differs between the graph and the export."""
    drawn = {p for n in graph_nets for p in n['pins']}

    def pad(p):
        """A footprint with two pads for one drawn pin (a connector's two Shell tabs) puts REF:Shell_1 in
        the netlist beside REF:Shell. Read such a pad as its drawn pin when only the pin is drawn."""
        m = re.match(r'(.+)_\d+$', p)
        return m.group(1) if m and p not in drawn and m.group(1) in drawn else p
    mine = {frozenset(n['pins']): n for n in graph_nets if len(n['pins']) > 1}
    theirs = {frozenset(pad(p) for p in v): k for k, v in ref_nets.items() if len(v) > 1}
    pin_net = {p: n for n in graph_nets for p in n['pins']}
    out = []
    for s, name in sorted(theirs.items(), key=lambda kv: kv[1]):
        if s in mine: continue
        got = {pin_net[p]['id'] for p in s if p in pin_net}
        out.append(dict(netlist_net=name, netlist_pins=sorted(s), graph_nets=sorted(got),
                        missing_in_graph=sorted(p for p in s if p not in pin_net)))
    all_ref = {p: k for k, v in ref_nets.items() for p in v}
    for s, n in mine.items():
        if s in theirs: continue
        out.append(dict(graph_net=n['id'], graph_signals=n['signals'], graph_pins=sorted(s),
                        netlist_nets=sorted({all_ref[p] for p in s if p in all_ref}),
                        missing_in_netlist=sorted(p for p in s if p not in all_ref)))
    return out


def bom_mismatch(rows, ref_rows):
    """Every line whose part number, quantity or designators differ between the SchDoc BOM and the export."""
    def key(rs):
        d = {}
        for r in rs:
            e = d.setdefault(r['pn'].strip(), [0, set()])
            try:
                q = float(r['qty'] or 0)
                if isinstance(e[0], str): raise ValueError
                e[0] += int(q) if q.is_integer() else q
            except ValueError:                        # non-numeric quantity ("A/R"): keep the texts
                e[0] = ' + '.join(x for x in (str(e[0]) if e[0] else '', str(r['qty'])) if x)
            e[1] |= set(r['designations'])
        return d
    a, b = key(rows), key(ref_rows)
    out = []
    for pn in sorted(set(a) | set(b)):
        if a.get(pn) == b.get(pn): continue
        sa, sb = a.get(pn, [0, set()]), b.get(pn, [0, set()])
        out.append(dict(pn=pn, schdoc_qty=sa[0], export_qty=sb[0],
                        schdoc_designators=sorted(sa[1], key=_natural), export_designators=sorted(sb[1], key=_natural),
                        only_in_schdoc=sorted(sa[1] - sb[1], key=_natural), only_in_export=sorted(sb[1] - sa[1], key=_natural)))
    return out


# ---------------- graph ----------------------------------------------------------------------------------

def schdoc_files(spec, job_path):
    """board "schdoc": a list of files, or {"folder": ..., "glob": "*.SchDoc"}."""
    if isinstance(spec, dict):
        folder = job_path(spec.get('folder', '.'))
        return sorted(glob.glob(os.path.join(folder, spec.get('glob', '*.SchDoc'))))
    if isinstance(spec, str): spec = [spec]
    return [job_path(f) for f in spec]


def build_board(name, B, job_path, parse_bom=None):
    files = schdoc_files(B.get('schdoc', []), job_path)
    if not files: raise SystemExit(f'{name}: no .SchDoc files found for "schdoc" {B.get("schdoc")!r}')
    comps, pin_names, groups, issues, scope = read_board(files, B.get('net_scope'))
    rows, excluded = board_bom(comps, B.get('dni_regex', DEFAULT_DNI))
    by_ref = {d: r for r in rows for d in r['designations']}
    devices = {}
    for (ref, pin), pname in pin_names.items():
        c = comps.get(ref)
        D = devices.setdefault(ref, dict(tag=ref, category=category(ref), pins=set(), functions=set(),
                                         sheets=set(c['sheets']) if c else set()))
        if pin: D['pins'].add(pin)
        if pname: D['functions'].add(pname)
    for ref, c in comps.items():                     # parts with no pins (board, fiducials) are devices too
        if c['kind'] == '2': continue                # graphical components are drawings, not devices
        devices.setdefault(ref, dict(tag=ref, category=category(ref), pins=set(), functions=set(), sheets=set(c['sheets'])))
    for t, D in devices.items():
        r = by_ref.get(t)
        D['bom'] = [dict(pos=r['pos'], pn=r['pn'], qty=r['qty'], supplier=r['sup'], description=r['desc'])] if r else []
        D['pn'] = [r['pn']] if r else []
        D['in_bom'] = bool(r)
        D['pin_aliases'] = {}
        D['pins'] = sorted(D['pins'], key=lambda s: (len(s), s)); D['functions'] = sorted(D['functions']); D['sheets'] = sorted(D['sheets'])
    devices = dict(sorted(devices.items(), key=lambda kv: _natural(kv[0])))
    netlist = []
    for g in sorted(groups, key=lambda g: (-len(g['pins']), sorted(g['pins']))):
        pins = sorted(f'{r}:{p}' for r, p in g['pins'])
        nid = f'N{len(netlist) + 1:04d}'
        sig = net_name(g['names'], g['pins'])
        sheets = sorted({s for r, _ in g['pins'] for s in (comps[r]['sheets'] if r in comps else ())})
        netlist.append(dict(id=nid, name=sig, signals=[sig], wires=[], pins=pins, sheets=sheets))
    checks = collections.defaultdict(list)
    checks['bom_excluded'] = excluded
    if B.get('netlist'):
        ref_nets = read_netlist(job_path(B['netlist']))
        if ref_nets:
            checks['netlist_export_mismatch'] = netlist_mismatch(netlist, ref_nets)
        else:                                        # an unreadable export must not look like a mismatch on every net
            issues.append(dict(type='netlist_format_unrecognised', file=os.path.basename(B['netlist']),
                               note='no nets read; expected an Altium ACCEL ASCII or Protel netlist'))
    bom_not_drawn = []
    if B.get('bom'):
        if parse_bom is None: from bom import parse_bom
        ref_rows = parse_bom(job_path(B['bom']))
        checks['bom_export_mismatch'] = bom_mismatch(rows, ref_rows)
        bom_not_drawn = sorted({d for r in ref_rows for d in r['designations']} - set(devices), key=_natural)
    g = dict(panel=name, schema='panel-graph/0', checks=checks, sheets={os.path.basename(f): os.path.splitext(os.path.basename(f))[0] for f in files},
             devices=devices, wires=[], jumpers=[], cables=[], nets=netlist, bom_designations_not_drawn=bom_not_drawn,
             inferred_devices=[], issues=issues)
    g['incomplete'] = any(i['type'] in ('unsupported_feature', 'sheet_entry_unlinked') for i in issues)
    g['source'] = dict(schematic=', '.join(os.path.basename(f) for f in files), bom=os.path.basename(B.get('bom') or ''),
                       netlist=os.path.basename(B.get('netlist') or ''), revision=B.get('revision', ''), drawing='',
                       kind='board', format='altium-schdoc', net_scope=scope)
    return g, rows


def board_rows(B, job_path):
    """BOM rows (parse_bom schema) of one board, read from its .SchDoc files."""
    comps = read_board(schdoc_files(B.get('schdoc', []), job_path), B.get('net_scope'))[0]
    return board_bom(comps, B.get('dni_regex', DEFAULT_DNI))[0]


def run(board):
    import cfg
    g, rows = build_board(board, cfg.board(board), cfg.job_path)
    cfg.dump(g, f'{board}_graph.json'); cfg.dump(rows, f'{board}_bom.json')
    c = g['checks']
    summary = dict(board=board, sheets=len(g['sheets']), devices=len(g['devices']), nets=len(g['nets']),
                   nets_2plus=sum(len(n['pins']) > 1 for n in g['nets']), bom_lines=len(rows),
                   bom_parts=sum(int(r['qty']) for r in rows), bom_excluded=len(c['bom_excluded']),
                   netlist_export_mismatch=len(c['netlist_export_mismatch']) if 'netlist_export_mismatch' in c else 'no netlist',
                   bom_export_mismatch=len(c['bom_export_mismatch']) if 'bom_export_mismatch' in c else 'no bom',
                   incomplete=g['incomplete'], issues=dict(collections.Counter(i['type'] for i in g['issues'])))
    cfg.dump(summary, f'{board}_selfcheck.json')
    return summary


if __name__ == '__main__':
    import cfg
    todo = sys.argv[1:] or cfg.BOARDS
    done = []
    for b in todo:
        s = run(b); print(json.dumps(s))
        done.append(f"{b}: {s['nets_2plus']} nets, {s['bom_lines']} BOM lines, netlist mismatch {s['netlist_export_mismatch']}, "
                    f"BOM mismatch {s['bom_export_mismatch']}" + (', INCOMPLETE' if s['incomplete'] else ''))
    print('board graphs: ' + ('; '.join(done) if done else 'no boards in job.json'))
