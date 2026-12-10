"""Read an Altium .PcbDoc and its Design Rule Check report, to confirm schematic findings against the layout.

    python -I altium_pcb.py <PcbDoc> [--drc <report .drc or .html>] [--json]

Library use (pcb_checks.py):
    pcb = read_pcbdoc(path)       pads (designator, pad, net, position, hole, plated), pours (layer, net, outline),
                                  layer names, board origin
    pcb_nets(pcb)                 {net name: {(designator, pad), ...}} from the pads
    drc_shorts(report, pcb)       the report's short-circuit violations, each judged against the layout:
                                  which nets the copper really joins, and whether a hole is plated

Why: a DRC line such as "Pad J2-(3613mil,283mil) on Multi-Layer And Polygon Region PWR" names the pour's
LAYER, not its net, and says nothing about plating. A pad on a non-plated hole cannot join the layers, and
pours of one net touching cannot short anything. So a short-circuit line is only a short when the copper it
touches carries two or more different nets through plated copper.

Format notes (read from files, as far as these streams show them): the PcbDoc is an OLE compound file.
Nets6, Components6, Polygons6 and Board6 hold |KEY=value| text records, each after a 4-byte length.
Pads6 holds binary records: a type byte, then six length-prefixed sub-records; the first is the pad name
(a Pascal string), the fifth the pad block: layer u8, flags u16, net u16 (0xFFFF none), u16, component u16
(0xFFFF none), u32, x i32, y i32, top/mid/bottom sizes (2 x i32 each), hole i32, three shape bytes,
rotation f64, plated u8. Lengths are in units of 1/10000 mil. Polygon vertices (VX<n>, VY<n>) are in mils,
absolute; DRC report and pad positions printed by Altium are relative to the board origin (Board6 ORIGINX/Y).
Component designators come from the designator texts in Texts6 (see _designators), falling back to the
Components6 SOURCEDESIGNATOR. Standard library only, plus the olefile copy shipped beside this file.
"""
import json, os, re, struct, sys

HERE = os.path.dirname(os.path.abspath(__file__))
if HERE not in sys.path:
    sys.path.insert(0, HERE)
import olefile  # noqa: E402  (bundled: scripts/olefile)

UNIT = 10000.0          # internal units per mil
# Altium layer ids: 1 TOP, 2..31 MID1..MID30, 32 BOTTOM, 39..54 internal planes, 74 Multi-Layer
LAYER_KEY = {1: 'TOP', 32: 'BOTTOM', 74: 'MULTILAYER', **{i: f'MID{i - 1}' for i in range(2, 32)},
             **{i: f'PLANE{i - 38}' for i in range(39, 55)}}


def _text_records(ole, name):
    if not ole.exists(name):
        return []
    d = ole.openstream(name).read()
    out, i = [], 0
    while i + 4 <= len(d):
        n = struct.unpack_from('<I', d, i)[0]; i += 4
        txt = d[i:i + n].decode('latin1').strip('\x00').strip('|'); i += n
        out.append(dict(kv.split('=', 1) for kv in txt.split('|') if '=' in kv))
    return out


def _designators(ole):
    """{component index: board designator} from the designator texts in Texts6.

    On a multichannel board the Components6 record holds only the logical SOURCEDESIGNATOR (C1), shared by
    every channel; the designator printed on the board (C1A, C1_CH2 ...) lives in the component's
    designator text. Texts6 records: a type byte, a length-prefixed text block (component u16 at offset 7,
    0xFFFF none; is-comment byte at 40, is-designator byte at 41), then the text as a length-prefixed
    Pascal string. Returns {} when the stream is missing or not laid out this way."""
    if not ole.exists('Texts6/Data'):
        return {}
    d = ole.openstream('Texts6/Data').read()
    out, i = {}, 0
    try:
        while i < len(d):
            i += 1
            n, = struct.unpack_from('<I', d, i); i += 4
            blk = d[i:i + n]; i += n
            n2, = struct.unpack_from('<I', d, i); i += 4
            txt = d[i:i + n2]; i += n2
            if len(blk) < 42 or blk[41] != 1 or not txt:
                continue
            comp, = struct.unpack_from('<H', blk, 7)
            name = txt[1:1 + txt[0]].decode('latin1').strip()
            if comp != 0xFFFF and name:
                out.setdefault(comp, name)
    except struct.error:
        return {}
    return out


def _mil(v):
    try:
        return float(str(v).lower().replace('mil', ''))
    except ValueError:
        return None


def read_pcbdoc(path):
    """Pads, pours and layer names of a .PcbDoc. Raises ValueError if it is not one this reader knows."""
    if not olefile.isOleFile(path):
        raise ValueError(f'{os.path.basename(path)}: not an OLE file')
    ole = olefile.OleFileIO(path)
    try:
        board = (_text_records(ole, 'Board6/Data') or [{}])[0]
        origin = (_mil(board.get('ORIGINX', '0')) or 0.0, _mil(board.get('ORIGINY', '0')) or 0.0)
        names = {}                                   # stack name (e.g. PWR) -> layer key (MID1)
        for k, v in board.items():
            m = re.fullmatch(r'LAYER(\d+)NAME', k)
            if m and int(m.group(1)) in LAYER_KEY:
                names[v.strip().upper()] = LAYER_KEY[int(m.group(1))]
        nets = [r.get('NAME') for r in _text_records(ole, 'Nets6/Data')]
        des = _designators(ole)                      # board designators (C1A) first: multichannel boards
        comps = [des.get(k) or r.get('DESIGNATOR') or r.get('SOURCEDESIGNATOR') or r.get('NAME')
                 for k, r in enumerate(_text_records(ole, 'Components6/Data'))]
        pours = []
        for r in _text_records(ole, 'Polygons6/Data'):
            pts, k = [], 0
            while f'VX{k}' in r and f'VY{k}' in r:
                pts.append((_mil(r[f'VX{k}']), _mil(r[f'VY{k}']))); k += 1
            n = r.get('NET', '')
            pours.append(dict(layer=(r.get('LAYER') or '').upper(), outline=pts,
                              net=nets[int(n)] if n.isdigit() and int(n) < len(nets) else None))
        pads = []
        if ole.exists('Pads6/Data'):
            d = ole.openstream('Pads6/Data').read()
            i = 0
            while i < len(d):
                i += 1                               # record type
                subs = []
                for _ in range(6):
                    if i + 4 > len(d):
                        raise ValueError('Pads6: truncated record')
                    n = struct.unpack_from('<I', d, i)[0]; i += 4
                    subs.append(d[i:i + n]); i += n
                nm = subs[0][1:1 + subs[0][0]].decode('latin1') if subs[0] else ''
                m = subs[4]
                if len(m) < 61:
                    raise ValueError('Pads6: pad block shorter than expected')
                layer = m[0]
                net, = struct.unpack_from('<H', m, 3)
                comp, = struct.unpack_from('<H', m, 7)
                x, y = struct.unpack_from('<ii', m, 13)
                hole, = struct.unpack_from('<i', m, 45)
                pads.append(dict(ref=comps[comp] if comp < len(comps) else None, pad=nm,
                                 net=nets[net] if net < len(nets) else None,
                                 layer=LAYER_KEY.get(layer, str(layer)),
                                 x=round(x / UNIT - origin[0], 3), y=round(y / UNIT - origin[1], 3),
                                 hole=round(hole / UNIT, 3), plated=bool(m[60])))
        return dict(origin=origin, layer_names=names, nets=nets, pads=pads, pours=pours)
    finally:
        ole.close()


def pcb_nets(pcb):
    out = {}
    for p in pcb['pads']:
        if p['ref'] and p['net'] and p['pad']:
            out.setdefault(p['net'], set()).add((p['ref'], p['pad']))
    return out


def _inside(pt, poly):
    x, y = pt; c = False
    for i in range(len(poly)):
        (x1, y1), (x2, y2) = poly[i], poly[i - 1]
        if (y1 > y) != (y2 > y) and x < (x2 - x1) * (y - y1) / (y2 - y1) + x1:
            c = not c
    return c


def pour_nets_at(pcb, layer_key, x, y):
    """Nets of the pours on a layer whose outline holds the point (board-origin mils)."""
    ox, oy = pcb['origin']
    return sorted({p['net'] for p in pcb['pours'] if p['layer'] == layer_key and p['net']
                   and len(p['outline']) > 2 and _inside((x + ox, y + oy), p['outline'])})


PAD_RE = re.compile(r'Pad\s+(?P<ref>[^\s(]*?)-(?P<pad>[^\s(]*)\((?P<x>-?[\d.]+)mil,(?P<y>-?[\d.]+)mil\)\s+on\s+(?P<layer>[\w-]+)', re.I)
POUR_RE = re.compile(r'Polygon Region\s*\((?:[^()]|\([^)]*\))*\)\s+(?P<layer>[\w-]+)', re.I)


def read_drc(path):
    """Short-circuit lines of an Altium DRC report (.drc text or .html): [(text, pads, pour layers)]."""
    with open(path, encoding='utf-8', errors='replace') as fh:
        raw = fh.read()
    if path.lower().endswith(('.html', '.htm')):
        raw = re.sub(r'<[^>]+>', '\n', raw)
        raw = raw.replace('&amp;', '&').replace('&lt;', '<').replace('&gt;', '>')
    out = []
    for line in raw.splitlines():
        if 'Short-Circuit Constraint: Between' not in line:
            continue
        body = line.split('Short-Circuit Constraint: Between', 1)[1].split('Location')[0].strip()
        out.append(dict(text=body,
                        pads=[m.groupdict() for m in PAD_RE.finditer(body)],
                        pour_layers=[m.group('layer') for m in POUR_RE.finditer(body)]))
    return out


def _find_pad(pcb, p):
    x, y = float(p['x']), float(p['y'])
    near = [q for q in pcb['pads'] if abs(q['x'] - x) < 0.6 and abs(q['y'] - y) < 0.6]
    named = [q for q in near if (q['ref'] or '') == p['ref'] and (q['pad'] or '') == p['pad']]
    return (named or near or [None])[0]


def drc_shorts(report_path, pcb):
    """Each short-circuit violation, grouped by the pad it is on (or the line, for track/pour pairs), judged:
       verdict 'short'      plated copper joins two or more different nets
               'no_short'   a non-plated hole (layers not joined), or every net touched is the same one
               'unknown'    the objects could not be placed in the layout"""
    groups = {}
    for v in read_drc(report_path):
        key = (v['pads'][0]['ref'], v['pads'][0]['pad'], v['pads'][0]['x'], v['pads'][0]['y']) if v['pads'] else (v['text'],)
        g = groups.setdefault(key, dict(lines=[], pads=v['pads'], layers=[]))
        g['lines'].append(v['text']); g['layers'] += v['pour_layers']
    out = []
    for key, g in groups.items():
        layers = sorted(set(g['layers']))
        res = dict(subject=(f'{key[0]}-{key[1]}' if len(key) > 1 else key[0][:60]), violations=len(g['lines']),
                   pour_layers=layers, lines=g['lines'][:12])
        pads = [_find_pad(pcb, p) for p in g['pads']]
        if not pads or any(p is None for p in pads):
            res.update(verdict='unknown', why='a pad in the report was not found in the PcbDoc at that position')
            out.append(res); continue
        pad = pads[0]
        res.update(pad=dict(ref=pad['ref'], pad=pad['pad'], net=pad['net'], x=pad['x'], y=pad['y'],
                            hole_mil=pad['hole'], plated=pad['plated']))
        nets, unplaced = set(n for n in (p['net'] for p in pads) if n), []
        for ly in layers:
            lk = pcb['layer_names'].get(ly.upper(), ly.upper())
            found = pour_nets_at(pcb, lk, pad['x'], pad['y'])
            res.setdefault('pour_nets', {})[ly] = found
            nets |= set(found)
            if not found:
                unplaced.append(ly)
        res['nets'] = sorted(nets)
        if pad['hole'] > 0 and not pad['plated'] and pad['layer'] == 'MULTILAYER':
            res.update(verdict='no_short', why=f"the pad is on a non-plated {pad['hole']:g} mil hole, so the copper "
                       f"layers are not joined through it (each layer's pour touches only the pad's own ring, if any)")
        elif len(nets) >= 2:
            res.update(verdict='short', why=f"plated copper on this pad touches nets {', '.join(sorted(nets))}")
        elif unplaced:
            res.update(verdict='unknown', why=f"no pour found at the pad on layer(s) {', '.join(unplaced)}")
        else:
            res.update(verdict='no_short', why=f"every pour it touches is net {next(iter(nets)) if nets else 'none'}"
                       + ('; the pad itself has no net, so give it that net' if not pad['net'] else ''))
        out.append(res)
    return out


def main(argv):
    if not argv:
        sys.exit(__doc__)
    path, drc, as_json = argv[0], None, '--json' in argv
    if '--drc' in argv:
        drc = argv[argv.index('--drc') + 1]
    pcb = read_pcbdoc(path)
    nets = pcb_nets(pcb)
    res = dict(pcbdoc=os.path.basename(path), pads=len(pcb['pads']), nets=len(nets), pours=len(pcb['pours']))
    if drc:
        res['drc_shorts'] = drc_shorts(drc, pcb)
    if as_json:
        print(json.dumps(res, indent=1))
        return
    print(f"{res['pcbdoc']}: {res['pads']} pads, {res['nets']} nets, {res['pours']} pours")
    for s in res.get('drc_shorts', []):
        print(f"  {s['subject']}: {s['violations']} violation(s), {s['verdict'].upper()}: {s['why']}")


if __name__ == '__main__':
    main(sys.argv[1:])
