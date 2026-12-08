"""Board graph (builds.json) for a PCB bundle: Altium .SchDoc sheets + netlist + BOM -> board-graph/0.

    python pcb_graph.py <bundle> [<bundle> ...] [--append] [--out <file>] [--quiet]

A bundle is a folder holding (in <bundle>/files/ or the bundle folder itself) the board's .SchDoc
sheets, its exported netlist (.NET), its BOM (.xlsx/.xlsm/.csv) and the schematic PDF. The PDF is
listed as a member but not read.

What it does, per bundle:
  1. Reads the .SchDoc sheets (altium.read_board) for parts, parameters, pin names and ERC pin types,
     and joins them into nets the way Altium does.
  2. Reads the netlist. The netlist is the connectivity of record: nets, names and members come from it.
     Every net whose pin set differs between the SchDoc and the netlist is a finding (error).
  3. Reads the BOM and matches it to the parts by designator. Parts not in the BOM, BOM designators
     not drawn, part numbers that differ between the BOM and the SchDoc, and quantities that do not
     match the designator count are findings.
  4. Classifies nets (ground, power with nominal voltage, bus), applies engineer-confirmed PCB-coil
     annotations (board-graph/net_annotations.csv), and runs the schematic-domain checks.
  5. Writes one build in the board-graph/0 shape the board viewer and shared_analyses.py read.

Where it writes:
  - No board-graph/builds.json yet: writes it, with this build as build 1.
  - builds.json exists: never touched unless --append is given. The new build (numbered after the last
    one) is written to board-graph/plugin_build.json, and board-graph/plugin_build_compare.md compares
    it with the latest existing build: parts, nets, net membership, pin types, net classes, findings,
    and which of the bundle's waivers still match a finding.
  - --append: adds the new build to the end of builds.json. Earlier builds are kept as they are.
Waivers, sign-offs, proposals, net annotations and attestations are only read, never written.
Waivers carry over by evidence hash or by subject key (the viewer and shared_analyses.py match both).

Needs Python 3.9+ and openpyxl (for .xlsx BOMs).
"""
import collections, csv, glob, hashlib, json, os, re, sys, uuid
from datetime import datetime, timezone
from pathlib import Path

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import altium                          # noqa: E402
from bom import parse_bom              # noqa: E402

csv.field_size_limit(10**9)
SCHEMA = 'board-graph/0'
BUILDER = 'panel-review pcb_graph/1'
NS = uuid.UUID('0b5d7a51-6c1e-4f53-9a43-3f1f6a0e2c77')
ELECTRICAL = {'0': 'Input', '1': 'IO', '2': 'Output', '3': 'OpenCollector', '4': 'Passive', '5': 'HiZ',
              '6': 'OpenEmitter', '7': 'Power'}
ELEMENT = {'test_point': 'testpoint'}          # altium.category -> board-graph element_type spelling
PASSIVE = {'resistor', 'capacitor', 'inductor', 'ferrite'}
MECHANICAL = {'testpoint', 'fiducial', 'mounting_hole', 'board', 'connector'}
SERIES_2PIN = {'resistor', 'inductor', 'ferrite'}
BUS_TOKENS = {'SDA', 'SCL', 'MOSI', 'MISO', 'SCK', 'SCLK', 'SDI', 'SDO', 'COPI', 'CIPO', 'CANH', 'CANL'}
OPEN_DRAIN_NAMES = re.compile(r'^(SDA|SCL|PG\d*|PGOOD\d*|POWER_?GOOD|nPG|SMBALERT|ALERT)$', re.I)
RAIL_NAME = re.compile(r'^[+-]?(VCC|VDD|VEE|VBAT|VBUS|VIN|VREF|AVCC|AVDD|DVCC|DVDD|VDDA|VDDIO|VCCIO|VCCA|VSYS|VPP|VLED)'
                       r'(?![A-Z])', re.I)
GROUND = re.compile(r'^(.*[_-])?(GND|AGND|DGND|PGND|SGND|GNDA|GNDD|VSS|VSSA|0V|EARTH|CHASSIS|SHIELD)([_-].*)?$', re.I)
VOLT = re.compile(r'(?<![\w.])\+?-?(\d+(?:\.\d+)?)V(\d+)?(?![A-Za-z0-9])|(?<![\w.])\+?(\d+)V(\d+)(?=_|$)', re.I)
DNI = altium.DEFAULT_DNI
SEV_ORDER = ('error', 'warning', 'info')


# ---------------------------------------------------------------------------------------- helpers
def canon_hash(obj):
    return hashlib.sha256(json.dumps(obj, sort_keys=True, separators=(',', ':'), ensure_ascii=False)
                          .encode('utf-8')).hexdigest()


def sha256_file(p):
    h = hashlib.sha256()
    with open(p, 'rb') as f:
        for chunk in iter(lambda: f.read(1 << 20), b''):
            h.update(chunk)
    return h.hexdigest()


def natural(s):
    return altium._natural(s or '')


def text(r, key):
    """A record value, preferring Altium's %UTF8% copy (which keeps characters such as the ohm sign)."""
    u = r.get('%UTF8%' + key)
    if u is not None:
        try:
            return u.encode('latin-1').decode('utf-8')
        except UnicodeError:
            pass
    return r.get(key)


def read_csv(p):
    p = Path(p)
    if not p.is_file() or not p.stat().st_size:
        return []
    with p.open(encoding='utf-8-sig', newline='') as f:
        return list(csv.DictReader(f))


SI = {'p': 1e-12, 'n': 1e-9, 'u': 1e-6, 'µ': 1e-6, 'μ': 1e-6, 'm': 1e-3, 'k': 1e3, 'K': 1e3, 'M': 1e6, 'G': 1e9,
      'R': 1.0, 'r': 1.0, 'Ω': 1.0, 'F': 1.0, 'H': 1.0}


UNIT = {'resistor': 'Ω', 'capacitor': 'F', 'inductor': 'H', 'ferrite': 'Ω'}
VALUE_PARAMS = {'resistor': ('Value', 'Resistance'), 'capacitor': ('Value', 'Capacitance'), 'inductor': ('Value', 'Inductance'),
                'ferrite': ('Value', 'Impedance')}


def fmt_value(x, et):
    """1e-07, capacitor -> '100nF'; 9310.0, resistor -> '9.31kΩ'."""
    if x is None:
        return None
    if x == 0:
        return '0' + UNIT.get(et, '')
    for pre, mul in (('G', 1e9), ('M', 1e6), ('k', 1e3), ('', 1.0), ('m', 1e-3), ('u', 1e-6), ('n', 1e-9), ('p', 1e-12)):
        if abs(x) >= mul * 0.9999999:
            return f'{round(x / mul, 6):g}{pre}{UNIT.get(et, "")}'
    return f'{x:g}{UNIT.get(et, "")}'


def value_si(v):
    """'100nF' -> 1e-07, '9.31kΩ' -> 9310.0, '4k7' -> 4700.0, '0R' -> 0.0; None when not a value."""
    if not v:
        return None
    s = v.strip().replace(' ', '').replace('Ω', '').replace('ohm', '').replace('Ohm', '')
    m = re.fullmatch(r'(\d+)([pnuµμmkKMGRr])(\d+)[FH]?', s)          # 4k7, 2R2
    if m:
        return float(f'{m.group(1)}.{m.group(3)}') * SI[m.group(2)]
    m = re.fullmatch(r'(\d+(?:\.\d+)?)([pnuµμmkKMG]?)[RrFH]?', s) or re.fullmatch(r'(\d+(?:\.\d+)?)([Rr])', s)
    if m:
        return float(m.group(1)) * (SI[m.group(2)] if m.group(2) else 1.0)
    return None


# ---------------------------------------------------------------------------------------- bundle
def find_members(bundle):
    """The bundle's input files by role. Looks in <bundle>/files/ first, then the bundle folder."""
    root = bundle / 'files' if (bundle / 'files').is_dir() else bundle
    allf = sorted(p for p in root.iterdir() if p.is_file())
    by_ext = lambda *ex: [p for p in allf if p.suffix.lower() in ex]
    sch = by_ext('.schdoc')
    nets = by_ext('.net')
    boms = [p for p in by_ext('.xlsx', '.xlsm', '.csv') if p.name.lower() != 'members.csv']
    if len(boms) > 1:                                              # prefer the one called a BOM
        named = [p for p in boms if re.search(r'bom|bill.?of.?mat', p.name, re.I)]
        boms = named or boms
    pdfs = by_ext('.pdf')
    prj = by_ext('.prjpcb')
    return dict(root=root, schdoc=sch, netlist=nets[0] if nets else None, bom=boms[0] if boms else None,
                pdf=pdfs, prjpcb=prj[0] if prj else None, extra_netlists=nets[1:], extra_boms=boms[1:])


def schdoc_extras(files):
    """Per component: params, lib_ref, description, footprint, kind, sheet; per (ref, pin): ERC type
    ('Input' when Altium omitted the key, marked default) and pin name. Same part/display-mode rules
    as altium.read_board."""
    comps, pins = {}, {}
    for fn in files:
        sh = os.path.splitext(os.path.basename(fn))[0]
        R = altium.records(fn)
        byidx = {i - 1: r for i, r in enumerate(R)}
        des = {r.get('OWNERINDEX'): text(r, 'TEXT') for r in R if r.get('RECORD') == '34'}
        live = {}
        for i, r in byidx.items():
            if r.get('RECORD') != '1':
                continue
            ref = (des.get(str(i)) or '').strip().lstrip('!')
            if not ref:
                continue
            kind = r.get('COMPONENTKINDVERSION2') or r.get('COMPONENTKIND') or '0'
            c = comps.setdefault(ref, dict(ref=ref, sheets=[], params={}, kind=kind, lib_ref=r.get('LIBREFERENCE'),
                                           design_item=r.get('DESIGNITEMID'),
                                           description=text(r, 'COMPONENTDESCRIPTION'), footprint=None))
            if sh not in c['sheets']:
                c['sheets'].append(sh)
            if kind != '2':
                live[i] = (r, ref)
        impl_owner = {}
        for i, r in byidx.items():
            if r.get('RECORD') == '41' and r.get('OWNERINDEX') is not None:
                own = byidx.get(int(r['OWNERINDEX']))
                if own and own.get('RECORD') == '1':
                    ref = (des.get(r['OWNERINDEX']) or '').strip().lstrip('!')
                    if ref in comps and r.get('NAME'):
                        comps[ref]['params'].setdefault(r['NAME'], text(r, 'TEXT'))
            elif r.get('RECORD') == '44':
                impl_owner[i] = r.get('OWNERINDEX')
        for i, r in byidx.items():
            if r.get('RECORD') == '45' and r.get('MODELTYPE') == 'PCBLIB':
                comp_idx = impl_owner.get(int(r.get('OWNERINDEX', -2)))
                ref = (des.get(comp_idx) or '').strip().lstrip('!') if comp_idx is not None else ''
                if ref in comps and (r.get('ISCURRENT') == 'T' or not comps[ref]['footprint']):
                    comps[ref]['footprint'] = r.get('MODELNAME')
        for r in R:
            if r.get('RECORD') != '2':
                continue
            own = live.get(int(r.get('OWNERINDEX', -2)))
            if own is None:
                continue
            c, ref = own
            if r.get('OWNERPARTID') not in ('-1', '0', c.get('CURRENTPARTID')):
                continue
            if (r.get('OWNERPARTDISPLAYMODE') or '0') != (c.get('DISPLAYMODE') or '0'):
                continue
            e = r.get('ELECTRICAL')
            pins[(ref, r.get('DESIGNATOR'))] = dict(name=text(r, 'NAME') or '', electrical=ELECTRICAL.get(e or '0', 'Input'),
                                                    electrical_source='schematic' if e is not None else 'default',
                                                    lib_ref=c.get('LIBREFERENCE'))
    return comps, pins


# ---------------------------------------------------------------------------------------- nets
def classify(name):
    """(net_class, voltage, net_class_source, voltage_source) from the net name."""
    raw = name or ''
    n = raw.lstrip('\\').replace('\\', '')
    if GROUND.match(n):
        return 'ground', None, 'rule:ground', None
    m = VOLT.search(n)
    if m and not re.match(r'^Net', n):
        if m.group(1):
            v = float(m.group(1) + ('.' + m.group(2) if m.group(2) else ''))
        else:
            v = float(f'{m.group(3)}.{m.group(4)}')
        if '-' in n[m.start():m.start() + 2] and not n[m.start():].startswith('+'):
            v = -v if n[m.start():m.start() + 1] == '-' else v
        src = 'rule:power_voltage_token' if m.start() == 0 else 'rule:power_prefixed_voltage_token'
        return 'power', v, src, 'name'
    if RAIL_NAME.match(n):
        return 'power', None, 'rule:power_rail_name', None
    toks = set(re.split(r'[_\-./\s]+', n.upper()))
    if toks & BUS_TOKENS:
        return 'bus', None, 'rule:bus', None
    return None, None, None, None


def active_low(name):
    """Only explicit marks: an Altium overbar (backslash after a letter), a leading ~ ! or /, or a
    trailing #. Suffixes such as _N or _L are too often 'negative' or 'left' to count."""
    return bool(re.search(r'\\|^[~!/]|#$', name or ''))


def read_annotations(bg):
    out = []
    for a in read_csv(bg / 'net_annotations.csv'):
        if a.get('revoked_at') or a.get('kind') != 'pcb_inductor':
            continue
        split = lambda s: [x for x in (s or '').strip('{}').split(',') if x]
        out.append(dict(id=a['annotation_id'], net=a.get('net_at_confirm'), ends=split(a.get('end_pins')),
                        members=split(a.get('members')), label=a.get('label'), confirmed_by=a.get('confirmed_by_name')))
    return out


# ---------------------------------------------------------------------------------------- findings
class Findings:
    def __init__(self):
        self.items, self.inputs = [], {}

    def add(self, rule, severity, detail, subject, inputs=None, **fields):
        """subject: 'ref=U3', 'net=SDA', 'mpn=X', 'pin=2;lib_ref=X', 'bom_line=4' or 'detail=<hash>'."""
        f = dict(rule=rule, severity=severity, detail=detail, subject_key=f'{rule}:{subject}', **fields)
        inputs = inputs or {}
        f['evidence_hash'] = canon_hash(dict(rule=rule, subject=f['subject_key'], inputs=inputs))
        self.items.append(f)
        if inputs:
            self.inputs[f['evidence_hash']] = inputs


def run_checks(F, ctx):
    comps, pins_by_ref, net_pins, net_info, sch_pins = ctx['comps'], ctx['pins_by_ref'], ctx['net_pins'], ctx['nets'], ctx['sch_pins']
    dnp = {r for r, c in comps.items() if c['dnp']}
    etype = {r: c['element_type'] for r, c in comps.items()}

    # single-pin and single-live-pin nets
    for n, ps in net_pins.items():
        refs = {p.split('.', 1)[0] for p in ps}
        if len(ps) == 1:
            F.add('single_pin_net', 'warning', f"Net '{n}' has one pin ({ps[0]}) - dangling.", f'net={n}',
                  dict(nets=[n], pins=ps), net=n)
        else:
            live = sorted(refs - dnp)
            if len(live) == 1 and len(refs) > 1:
                F.add('single_live_pin_net', 'info', f"Net '{n}' has one populated pin ({live[0]}); the rest are DNI.",
                      f'net={n}', dict(nets=[n], pins=ps), net=n)

    # parts with every pin on one net, PCB coils
    for r, ps in pins_by_ref.items():
        if r in dnp or len(ps) < 2:
            continue
        nets = {net for _, net in ps}
        if len(nets) != 1:
            continue
        n = next(iter(nets)); coil = net_info[n].get('pcb_inductor')
        pl = sorted(f'{r}.{p}' for p, _ in ps)
        if coil:
            F.add('component_across_pcb_inductor', 'info',
                  f"{r} ({etype[r]}) is across PCB coil {coil['label']} (net '{n}', ends {'/'.join(coil['ends'])}; "
                  f"engineer-confirmed annotation) - the netlist joins the coil's ends, so this is not a short.",
                  f'ref={r}', dict(nets=[n], pins=pl, net_annotations=[coil['source']]), ref=r)
        elif etype[r] != 'testpoint':
            F.add('component_pins_single_net', 'warning', f"{r} ({etype[r]}): every pin ({', '.join(pl)}) is on net '{n}' - shorted.",
                  f'ref={r}', dict(nets=[n], pins=pl), ref=r)

    # unconnected symbol pins
    for r, c in comps.items():
        if r in dnp or not pins_by_ref.get(r):
            continue
        used = {p for p, _ in pins_by_ref[r]}
        un = sorted((p for (rr, p) in sch_pins if rr == r and p not in used), key=natural)
        c['unconnected_pins'] = un
        if un and c['element_type'] not in MECHANICAL | PASSIVE:
            desc = ', '.join(f"{p} {sch_pins[(r, p)]['name']}".strip() for p in un)
            F.add('unconnected_symbol_pins', 'info', f'{r}: {len(un)} symbol pin(s) left unconnected: {desc}',
                  f'ref={r}', dict(pins=[f'{r}.{p}' for p in un]), ref=r)

    # pin types that differ between instances of one symbol
    by_lib = collections.defaultdict(lambda: collections.defaultdict(lambda: collections.defaultdict(list)))
    for (r, p), info in sch_pins.items():
        if comps.get(r) and comps[r]['lib_ref'] and info['electrical_source'] == 'schematic':
            by_lib[comps[r]['lib_ref']][p][info['electrical']].append(r)
    for lib, pp in sorted(by_lib.items()):
        for p, types in sorted(pp.items(), key=lambda kv: natural(kv[0])):
            if len(types) > 1:
                desc = '; '.join(f"{t}: {', '.join(sorted(rs, key=natural))}" for t, rs in sorted(types.items()))
                F.add('inconsistent_pin_type_across_instances', 'warning',
                      f"Symbol '{lib}' pin {p} is typed differently across instances: {desc}",
                      f'pin={p};lib_ref={lib}', dict(pins=sorted(f'{r}.{p}' for rs in types.values() for r in rs), library=[lib]),
                      lib_ref=lib)

    # power pins on nets no rule classifies
    for n, ps in net_pins.items():
        if net_info[n]['net_class']:
            continue
        pw = [p for p in ps if ctx['pin_attr'].get(p, {}).get('electrical') == 'Power']
        if pw:
            labelled = ', '.join(f"{p.split('.')[0]}.{ctx['pin_attr'][p]['pin_name'] or p.split('.', 1)[1]}" for p in pw)
            F.add('power_pin_on_unclassified_net', 'info',
                  f"Net '{n}' carries Power pin(s) ({labelled}) but its name matches no rail rule - an unnamed or internally-regulated rail.",
                  f'net={n}', dict(nets=[n], pins=pw), net=n)

    # open-drain / I2C signals without a pull-up on their traced path
    rail = {n for n, i in net_info.items() if i['net_class'] == 'power'}
    for n in sorted(net_pins):
        ps = net_pins[n]
        od = [p for p in ps if p.split('.')[0] not in dnp and (
            ctx['pin_attr'].get(p, {}).get('electrical') in ('OpenCollector', 'OpenEmitter')
            or OPEN_DRAIN_NAMES.match(ctx['pin_attr'].get(p, {}).get('pin_name') or ''))]
        if not od and not OPEN_DRAIN_NAMES.match(n):
            continue
        if not od and not any(etype.get(p.split('.')[0]) in ('ic',) for p in ps):
            continue
        group, pulled, todo = {n}, False, [n]
        while todo:
            cur = todo.pop()
            for p in net_pins[cur]:
                r = p.split('.')[0]
                if r in dnp or etype.get(r) not in SERIES_2PIN or len(pins_by_ref.get(r, ())) != 2:
                    continue
                far = [net for _, net in pins_by_ref[r] if net != cur]
                if not far:
                    continue
                if far[0] in rail:
                    pulled = pulled or etype[r] == 'resistor'
                elif far[0] not in group and net_info[far[0]]['net_class'] != 'ground':
                    group.add(far[0]); todo.append(far[0])
        if pulled:
            continue
        gp = sorted(p for g in group for p in net_pins[g])
        names = ' / '.join(sorted(group))
        users = ', '.join(f"{p.split('.')[0]}.{ctx['pin_attr'][p]['pin_name'] or p.split('.', 1)[1]}" for p in (od or ps)[:6])
        conns = sorted(p for p in gp if etype.get(p.split('.')[0]) == 'connector')
        if conns:
            F.add('open_drain_pullup_offboard', 'info',
                  f"Open-drain/I2C signal {names} ({users}) has no pull-up on this board; it leaves through {', '.join(conns)} - confirm the pull-up is on the mating board.",
                  f'net={n}', dict(nets=sorted(group), pins=gp), net=n)
        else:
            F.add('open_drain_no_pullup', 'warning',
                  f"Open-drain/I2C signal {names} ({users}) has no pull-up to a rail anywhere on its traced path.",
                  f'net={n}', dict(nets=sorted(group), pins=gp), net=n)


# ---------------------------------------------------------------------------------------- build
def build(bundle, prev=None, created_at=None):
    bundle = Path(bundle)
    M = find_members(bundle)
    if not M['schdoc']:
        raise SystemExit(f'{bundle.name}: no .SchDoc files in {M["root"]}')
    if not M['netlist']:
        raise SystemExit(f'{bundle.name}: no netlist (.NET) in {M["root"]}')
    bg = bundle / 'board-graph'
    F = Findings()
    files = [str(p) for p in M['schdoc']]

    # 1 SchDoc
    s_comps, _pin_names, s_groups, issues, scope = altium.read_board(files)
    extras, sch_pins = schdoc_extras(files)
    s_nets = [dict(id=altium.net_name(g['names'], g['pins']), signals=[altium.net_name(g['names'], g['pins'])],
                   pins={f'{r}:{p}' for r, p in g['pins']}) for g in s_groups]

    # 2 netlist
    nl = altium.read_netlist(str(M['netlist']))
    if not nl:
        raise SystemExit(f'{bundle.name}: {M["netlist"].name} is not an Altium netlist this reader knows')
    for m in altium.netlist_mismatch(s_nets, nl):
        if 'netlist_net' in m:
            n = m['netlist_net']
            F.add('netlist_schdoc_mismatch', 'error',
                  f"Netlist net '{n}' ({', '.join(m['netlist_pins'][:8])}) is not one net in the .SchDoc sheets"
                  f" (there: {', '.join(m['graph_nets']) or 'none'}; missing {', '.join(m['missing_in_graph']) or 'none'}).",
                  f'net={n}', dict(nets=[n], pins=[p.replace(':', '.') for p in m['netlist_pins']]), net=n)
        else:
            F.add('netlist_schdoc_mismatch', 'error',
                  f"SchDoc net {m['graph_signals'][0]} ({', '.join(m['graph_pins'][:8])}) is not one net in the netlist"
                  f" (there: {', '.join(m['netlist_nets']) or 'none'}).",
                  f"detail={canon_hash(m['graph_pins'])[:12]}", dict(pins=[p.replace(':', '.') for p in m['graph_pins']]))
    for i in issues:
        F.add('schdoc_' + i['type'], 'warning', f"{i.get('sheet')}: {i.get('feature') or i.get('entry') or ''} {i.get('note', '')}".strip(),
              f"detail={canon_hash(i)[:12]}", dict(issue=i))
    net_pins = {n: sorted((p.replace(':', '.') for p in ps), key=natural) for n, ps in nl.items()}
    pin_net = {}
    for n, ps in nl.items():
        for p in ps:
            r, pn = p.split(':', 1)
            pin_net[(r, pn)] = n
    refs = sorted({r for r, _ in pin_net}, key=natural)
    pins_by_ref = collections.defaultdict(list)
    for (r, p), n in pin_net.items():
        pins_by_ref[r].append((p, n))

    unann = sorted(r for r in set(extras) | set(refs) if re.search(r'[?]|TBD', r, re.I))
    if unann:
        F.add('preflight_ref_unannotated', 'info',
              f"{len(unann)} .SchDoc designator(s) are not annotated parts and were not checked against the netlist: {', '.join(unann)}.",
              f'detail={canon_hash(unann)[:12]}', dict(refs=unann), ref=None)
    for r in refs:
        if r not in extras:
            F.add('netlist_part_not_in_schdoc', 'error', f'{r} is in the netlist but on no .SchDoc sheet.', f'ref={r}', dict(refs=[r]), ref=r)

    # 3 BOM
    bom_rows = parse_bom(str(M['bom']), columns=None, sheet=None, header_row=None) if M['bom'] else []
    bom_by_ref = {}
    for r in bom_rows:
        for d in r['designations']:
            bom_by_ref[d.lstrip('!')] = r
        if r.get('qty_mismatch'):
            F.add('bom_quantity_mismatch', 'warning',
                  f"BOM line {r['pos']} ({r['pn']}): quantity {r['qty']} but {len(r['designations'])} designators ({r['des']}).",
                  f"bom_line={r['pos']}", dict(bom_line=r['pos'], qty=r['qty'], designators=r['designations']), mpn=r['pn'] or None)

    comps = {}
    for r in refs:
        x = extras.get(r, dict(params={}, sheets=[], lib_ref=None, description=None, footprint=None, kind='0'))
        p = x['params']
        b = bom_by_ref.get(r)
        et = ELEMENT.get(altium.category(r), altium.category(r))
        comment = p.get('Comment')
        is_dnp = bool(re.search(DNI, comment or '', re.I))
        sch_pn = (p.get('Manufacturer Part Number') or '').strip() or None
        val, vsrc, vsi = None, None, None
        if et in PASSIVE:
            for k in VALUE_PARAMS[et] + ('Comment',):
                vsi = value_si(p.get(k))
                if vsi is not None:
                    val, vsrc = fmt_value(vsi, et), 'schematic' if k != 'Comment' else 'schematic_comment'
                    break
        if b:
            status = 'present'
        elif is_dnp:
            status = 'dnp'
        elif et in ('testpoint', 'fiducial', 'mounting_hole', 'board'):
            status = 'exempt'
        else:
            status = 'missing'
        comps[r] = dict(
            id=f'C::{r}', label=r, element_type=et, dnp=is_dnp, dnp_source='comment' if is_dnp else None,
            value=val, value_si=vsi, value_source=vsrc, rating=None, ratings=None,
            comment=comment, lib_ref=x['lib_ref'], library=None,
            package=p.get('Case/Package') or p.get('Package') or x['footprint'], footprint=x['footprint'],
            part_number=(b['pn'] if b and b['pn'] else sch_pn), manufacturer=(b or {}).get('sup') or p.get('Manufacturer') or None,
            description=(b or {}).get('desc') or x['description'] or None,
            bom_line=(b.get('row') or (int(b['pos']) if str(b.get('pos', '')).isdigit() else None)) if b else None,
            bom_status=status, bom_notes=[], sheet=x['sheets'][0] if x['sheets'] else None,
            model=None, model_status='dnp' if is_dnp else 'passive' if et in PASSIVE else 'mechanical' if et in MECHANICAL else 'none',
            datasheet=None, datasheet_match=None, datasheet_evidence=None,
            bidirectional=False, bidirectional_source=None, pass_through=[], unconnected_pins=[])
        if b and sch_pn and b['pn'] and re.sub(r'[\s-]', '', b['pn']).lower() != re.sub(r'[\s-]', '', sch_pn).lower():
            F.add('bom_part_number_differs', 'warning',
                  f"{r}: BOM line {b['pos']} says {b['pn']}, the schematic part says {sch_pn}.",
                  f'ref={r}', dict(refs=[r], bom=b['pn'], schdoc=sch_pn), ref=r, mpn=b['pn'])
        if status == 'missing':
            kind = f" (schematic part kind: {altium.KIND[x['kind']]})" if x['kind'] in altium.NO_BOM_KINDS else ''
            F.add('bom_omission', 'info', f'{r} ({sch_pn}) is not a BOM part: no BOM line for this designator{kind}.',
                  f'ref={r}', dict(refs=[r]), ref=r)
        if b and is_dnp:
            F.add('bom_lists_dnp_part', 'warning', f"{r} is marked do-not-install on the schematic ({comment}) but BOM line {b['pos']} lists it.",
                  f'ref={r}', dict(refs=[r], bom_line=b['pos']), ref=r)
    drawn = set(extras)
    for d, b in sorted(bom_by_ref.items(), key=lambda kv: natural(kv[0])):
        if d not in drawn:
            F.add('bom_designator_not_in_schematic', 'warning', f"BOM line {b['pos']} ({b['pn']}) lists {d}, which is on no .SchDoc sheet.",
                  f'ref={d}', dict(refs=[d], bom_line=b['pos']), ref=d, mpn=b['pn'] or None)

    # pins
    pin_attr = {}
    pins = []
    for (r, p), n in sorted(pin_net.items(), key=lambda kv: (natural(kv[0][0]), natural(kv[0][1]))):
        s = sch_pins.get((r, p), {})
        name = s.get('name') or None
        et = comps[r]['element_type']
        pol, pol_src = None, None
        if et in ('diode', 'led'):
            nm = (name or p).upper()
            pol = 'anode' if nm in ('A', 'ANODE', '+') or nm.startswith('A') and len(nm) <= 2 else \
                  'cathode' if nm in ('K', 'C', 'CATHODE', '-') or nm.startswith('K') and len(nm) <= 2 else 'unknown'
            pol_src = 'name' if pol != 'unknown' else 'unknown'
        pins.append(dict(pin=p, source=f'C::{r}', target=f'N::{n}', pin_name=name, electrical=s.get('electrical'),
                         electrical_source=s.get('electrical_source'), polarity=pol, polarity_source=pol_src,
                         function=None, function_source=None, ds_name=None, ds_type=None, output_role=None,
                         output_role_source=None))
        pin_attr[f'{r}.{p}'] = dict(electrical=s.get('electrical'), pin_name=name)

    # nets
    anns = read_annotations(bg)
    nets = {}
    for n in sorted(nl, key=natural):
        c, v, cs, vs = classify(n)
        nets[n] = dict(id=f'N::{n}', label=n, net_class=c, net_class_source=cs, voltage=v, voltage_source=vs,
                       active_low=active_low(n))
    for a in anns:
        members = set(a['members'])
        hit = next((n for n in nl if {p.replace(':', '.') for p in nl[n]} == members), None)
        if hit:
            nets[hit]['pcb_inductor'] = dict(label=a['label'], ends=a['ends'], source=f"annotation {a['id'][:8]}",
                                             confirmed_by=a['confirmed_by'])
        else:
            F.add('net_annotation_stale', 'warning',
                  f"PCB-coil annotation {a['label']} ({a['id'][:8]}) was confirmed on net '{a['net']}' with {', '.join(a['members'])}; no net has those members now.",
                  f"detail={a['id'][:12]}", dict(annotation=a['id'], members=a['members']))

    ctx = dict(comps=comps, pins_by_ref=pins_by_ref, net_pins=net_pins, nets=nets, sch_pins=sch_pins, pin_attr=pin_attr)
    run_checks(F, ctx)
    findings = sorted(F.items, key=lambda f: (SEV_ORDER.index(f['severity']) if f['severity'] in SEV_ORDER else 9, f['rule'], f['subject_key']))
    by_sev = collections.Counter(f['severity'] for f in findings)

    # schematic parts with no net
    unconnected_sch = [dict(ref=r, comment=x['params'].get('Comment'), element_type=ELEMENT.get(altium.category(r), altium.category(r)))
                       for r, x in sorted(extras.items(), key=lambda kv: natural(kv[0]))
                       if r not in pins_by_ref and x['kind'] != '2' and r not in unann]

    # insights
    comp_list = [comps[r] for r in refs]
    rails = []
    for n, i in nets.items():
        if i['net_class'] != 'power':
            continue
        ps = net_pins[n]
        loads = sorted({p.split('.')[0] for p in ps if comps[p.split('.')[0]]['element_type'] not in PASSIVE}, key=natural)
        caps = sum(1 for p in ps if comps[p.split('.')[0]]['element_type'] == 'capacitor'
                   and any(nets[nn]['net_class'] == 'ground' for _, nn in pins_by_ref[p.split('.')[0]]))
        rails.append(dict(net=n, **{'class': 'power'}, voltage=i['voltage'], loads=loads, pin_count=len(ps),
                          power_pins=[f"{p.split('.')[0]}.{pin_attr[p]['pin_name'] or p.split('.', 1)[1]}" for p in ps
                                      if pin_attr[p]['electrical'] == 'Power'], decoupling_caps=caps))
    buses = [dict(net=n, members=sorted({p.split('.')[0] for p in net_pins[n]}, key=natural)) for n, i in nets.items() if i['net_class'] == 'bus']
    blocks = collections.defaultdict(lambda: dict(count=0, active=[]))
    for c in comp_list:
        b = blocks[c['sheet'] or '?']; b['count'] += 1
        if c['element_type'] in ('ic', 'led', 'diode', 'transistor', 'crystal', 'relay') and not c['dnp']:
            b['active'].append(c['label'])
    for b in blocks.values():
        b['active'].sort()
    missing = [c['label'] for c in comp_list if c['bom_status'] == 'missing']
    insights = dict(
        rails=rails, buses=buses, power_tree=[],
        component_mix=dict(collections.Counter(c['element_type'] for c in comp_list)),
        functional_blocks=dict(sorted(blocks.items())),
        coverage=dict(dnp=[c['label'] for c in comp_list if c['dnp']],
                      schematic=f'schematic data for {sum(1 for r in refs if r in extras)}/{len(refs)} netlist components from {len(files)} sheets; '
                                f'{len([r for r in extras if r not in pin_net and r not in [u["ref"] for u in unconnected_sch]])} schematic-only',
                      bom_missing=missing,
                      lib_ref_differs_from_mpn=sorted({(c['part_number'], c['lib_ref']) for c in comp_list
                                                       if c['part_number'] and c['lib_ref'] and c['element_type'] not in PASSIVE
                                                       and c['part_number'] != c['lib_ref']}),
                      active_parts_without_datasheet=[], unconnected_schematic_components=unconnected_sch),
        datasheet_pin_tables={})
    insights['coverage']['lib_ref_differs_from_mpn'] = [list(x) for x in insights['coverage']['lib_ref_differs_from_mpn']]

    summary = dict(
        nets=len(nets), components=len(comp_list), pin_instances=len(pins),
        net_class_counts=dict(collections.Counter(i['net_class'] or 'signal_or_unclassified' for i in nets.values())),
        bom_lines_matched=sum(1 for c in comp_list if c['bom_status'] == 'present'),
        components_with_value=sum(1 for c in comp_list if c['value']),
        pins_with_defaulted_type=sum(1 for p in pins if p['electrical_source'] == 'default'),
        components_with_datasheet=0,
        pins_with_electrical_type=sum(1 for p in pins if p['electrical']),
        pins_with_datasheet_function=0)

    # provenance + sources
    members = []
    for role, ps in (('netlist', [M['netlist']]), ('bill_of_materials', [M['bom']] if M['bom'] else []),
                     ('schematic', M['schdoc']), ('schematic_pdf', M['pdf']), ('prjpcb', [M['prjpcb']] if M['prjpcb'] else [])):
        for p in ps:
            members.append(dict(name=p.name, role=role, size=p.stat().st_size, sha256=sha256_file(p)))
    digest = canon_hash(sorted((m['name'], m['sha256']) for m in members))
    prev_sources = (prev or {}).get('sources') or {}
    bundle_id = prev_sources.get('bundle_id') or str(uuid.uuid5(NS, bundle.name))
    board = ((prev or {}).get('graph') or {}).get('board') or bundle.name
    build_no = (prev or {}).get('build_no', 0) + 1
    incomplete = any(f['rule'] in ('netlist_schdoc_mismatch', 'netlist_part_not_in_schdoc') or f['rule'].startswith('schdoc_unsupported')
                     for f in findings)
    created_at = created_at or datetime.now(timezone.utc).isoformat()
    graph = dict(
        board=board, build=build_no, mode='hookup', schema_version=SCHEMA, completeness='incomplete' if incomplete else 'complete',
        components=comp_list, pins=pins, nets=list(nets.values()),
        erc=dict(count=len(findings), findings=findings, by_severity={s: by_sev.get(s, 0) for s in SEV_ORDER}, finding_inputs=F.inputs),
        summary=summary, insights=insights, spice=None, spice_validation=None,
        datasheet_coverage=dict(scope='hookup', required=0, found_required=0, found={}, missing={}, skipped=[], complete=None,
                                note='Not computed by pcb_graph.py: datasheet checks run in the review stages.'),
        unconnected_schematic_components=unconnected_sch,
        provenance=dict(schema='provenance/1', digest=digest, members=[{k: m[k] for k in ('name', 'role', 'sha256')} for m in members]),
        conventions=dict(
            scope='Schematic-domain only: no SI, PDN impedance/IR-drop, DRC/DFM, thermal or EMI.',
            schema='board-graph/0 - DB-free, per-board, schematic-domain; written by the panel-review plugin (pcb_graph.py).',
            sources='Nets and members from the exported netlist; pin names, ERC pin types, parameters and footprints from the .SchDoc sheets; part numbers from the BOM by designator.',
            tracing='Open-drain pull-up search passes through 2-pin R/L/ferrite parts whose far side is not a rail or ground; DNI parts are never traversed.',
            not_computed='Datasheet checks (pin_name_differs_from_datasheet, supply_near_abs_max, setting_resistor_missing, control_pin_only_external), part-library models, SPICE.',
            read_these_attributes_not_heuristics={
                'pin.polarity': 'anode|cathode|unknown (diodes/LEDs only), from the pin name. null on other parts.',
                'absent values': "null, never ''.",
                'net.pcb_inductor': 'present ONLY on a net an engineer confirmed is a PCB-trace coil (board-graph/net_annotations.csv). Its member pins are on the coil, not tied together.',
                'component.model_status': 'passive|mechanical|dnp|none.',
                'component.dnp / dnp_source': 'true = Do Not Install (schematic Comment matches DNI/DNP/DNF/NOT FITTED/NO POP).',
                'component.bom_status': 'present|dnp|exempt (test points, fiducials, holes, board, no-BOM kinds)|missing.',
                'pin.electrical / electrical_source': ".SchDoc type; 'default' = key omitted by Altium (inferred Input) - treat cautiously.",
                'net.net_class / net_class_source / voltage': 'power|ground|bus|null; rails carry nominal V parsed from the name.',
                'erc.findings[].subject_key / evidence_hash': 'subject_key = <rule>:<subject>, what a waiver names; evidence_hash = sha256 of {rule, subject, inputs} (inputs in erc.finding_inputs).'}),
    )
    out = dict(
        build_id=str(uuid.uuid5(NS, f'{bundle_id}/{digest}/{build_no}')), build_no=build_no, schema_version=SCHEMA, mode='hookup',
        incomplete=incomplete, graph=graph, compact=None,
        summary=dict(erc={s: by_sev.get(s, 0) for s in SEV_ORDER}, nets=summary['nets'], components=summary['components'],
                     pin_instances=summary['pin_instances'], completeness=graph['completeness'],
                     net_class_counts=summary['net_class_counts'], bom_lines_matched=summary['bom_lines_matched']),
        sources=dict(board=board, bundle_id=bundle_id, members=members, variant=None,
                     versions=dict(builder=BUILDER, schema=SCHEMA, net_scope=scope)),
        created_at=created_at)
    return out


# ---------------------------------------------------------------------------------------- waivers + compare
def waivers(bg):
    return [w for w in read_csv(bg / 'waivers.csv') if not w.get('revoked_at')]


def subject_key(f):
    if f.get('subject_key'):
        return f['subject_key']
    for k in ('ref', 'net', 'lib_ref', 'mpn'):
        if f.get(k):
            return f"{f['rule']}:{k}={f[k]}"
    return None


def waiver_match(findings, ws):
    """{waiver_id: 'evidence_hash'|'subject_key'|None} the way the viewer matches them."""
    hs = {f.get('evidence_hash') for f in findings}
    ks = {subject_key(f) for f in findings}
    return {w['waiver_id']: 'evidence_hash' if w['evidence_hash'] in hs else 'subject_key' if w['subject_key'] in ks else None for w in ws}


def compare(old, new, ws, signoffs):
    og, ng = old['graph'], new['graph']
    L = [f"# Plugin build vs build {old['build_no']} - {ng['board']}", '',
         f"New build {new['build_no']} (pcb_graph.py) compared with existing build {old['build_no']} ({old.get('created_at', '')[:10]}).", '']
    oc, nc = {c['label']: c for c in og['components']}, {c['label']: c for c in ng['components']}
    on = {n['label']: n for n in og['nets']}; nn = {n['label']: n for n in ng['nets']}
    def members(g):
        d = collections.defaultdict(set)
        for p in g['pins']:
            d[p['target'][3:]].add(f"{p['source'][3:]}.{p['pin']}")
        return d
    om, nm = members(og), members(ng)
    same_part = {frozenset(v) for v in om.values()} == {frozenset(v) for v in nm.values()}
    L += ['## Connectivity', '',
          f"- Components: {len(oc)} -> {len(nc)}; only in old: {sorted(set(oc) - set(nc), key=natural) or 'none'}; only in new: {sorted(set(nc) - set(oc), key=natural) or 'none'}",
          f"- Nets: {len(on)} -> {len(nn)}; only in old: {sorted(set(on) - set(nn))[:20] or 'none'}; only in new: {sorted(set(nn) - set(on))[:20] or 'none'}",
          f"- Pin instances: {len(og['pins'])} -> {len(ng['pins'])}",
          f"- Net membership (pin sets) identical: {'yes' if same_part else 'NO'}",
          f"- Nets whose members changed: {sorted(n for n in set(om) & set(nm) if om[n] != nm[n])[:20] or 'none'}", '']
    op = {(p['source'], p['pin']): p for p in og['pins']}
    diffs = collections.Counter()
    ex = collections.defaultdict(list)
    for p in ng['pins']:
        o = op.get((p['source'], p['pin']))
        if not o:
            continue
        for k in ('pin_name', 'electrical', 'electrical_source', 'polarity'):
            if (o.get(k) or None) != (p.get(k) or None):
                diffs[k] += 1
                if len(ex[k]) < 5:
                    ex[k].append(f"{p['source'][3:]}.{p['pin']}: {o.get(k)!r} -> {p.get(k)!r}")
    L += ['## Pins', ''] + [f"- {k} differs on {v} pins, e.g. {'; '.join(ex[k])}" for k, v in diffs.items()] + (['- pin names, ERC types and polarity identical'] if not diffs else []) + ['']
    def fix(v):                                    # older builds stored UTF-8 text read as cp1252 ('Î©' for 'Ω')
        if isinstance(v, str):
            try:
                return v.encode('cp1252').decode('utf-8')
            except UnicodeError:
                return v
        return v
    cd = collections.Counter(); cex = collections.defaultdict(list)
    for r, c in nc.items():
        o = oc.get(r)
        if not o:
            continue
        for k in ('element_type', 'part_number', 'dnp', 'bom_status', 'bom_line', 'value', 'sheet', 'lib_ref', 'package'):
            if (fix(o.get(k)) if o.get(k) != '' else None) != c.get(k):
                cd[k] += 1
                if len(cex[k]) < 4:
                    cex[k].append(f'{r}: {o.get(k)!r} -> {c.get(k)!r}')
    L += ['## Components', ''] + [f"- {k} differs on {v}, e.g. {'; '.join(cex[k])}" for k, v in sorted(cd.items())] + (['- no differences'] if not cd else []) + ['']
    ncd = [f"{n}: {on[n]['net_class']}/{on[n]['voltage']} -> {nn[n]['net_class']}/{nn[n]['voltage']}" for n in sorted(set(on) & set(nn))
           if (on[n]['net_class'], on[n]['voltage']) != (nn[n]['net_class'], nn[n]['voltage'])]
    coil = lambda g: sorted(n['label'] for n in g['nets'] if n.get('pcb_inductor'))
    L += ['## Net classes', '', f"- {len(ncd)} nets classified differently" + (': ' + '; '.join(ncd[:15]) if ncd else ''),
          f"- PCB-coil nets: old {coil(og)}, new {coil(ng)}", '']
    orules = collections.Counter((f['rule'], f['severity']) for f in og['erc']['findings'])
    nrules = collections.Counter((f['rule'], f['severity']) for f in ng['erc']['findings'])
    L += ['## Findings', '', '| rule | severity | old | new |', '|---|---|---|---|']
    for k in sorted(set(orules) | set(nrules)):
        L.append(f'| {k[0]} | {k[1]} | {orules.get(k, 0)} | {nrules.get(k, 0)} |')
    okeys = {subject_key(f) for f in og['erc']['findings']}
    nkeys = {subject_key(f) for f in ng['erc']['findings']}
    L += ['', f"- Subjects only in old: {sorted(k for k in okeys - nkeys if k)[:25] or 'none'}",
          f"- Subjects only in new: {sorted(k for k in nkeys - okeys if k)[:25] or 'none'}", '']
    wo, wn = waiver_match(og['erc']['findings'], ws), waiver_match(ng['erc']['findings'], ws)
    L += ['## Waivers', '', f"{len(ws)} active waivers in waivers.csv (read only, not changed).",
          f"- Matching a finding in build {old['build_no']}: {sum(1 for v in wo.values() if v)}",
          f"- Matching a finding in the new build: {sum(1 for v in wn.values() if v)} "
          f"({sum(1 for v in wn.values() if v == 'evidence_hash')} by evidence hash, {sum(1 for v in wn.values() if v == 'subject_key')} by subject key)"]
    lost = [w for w in ws if wo[w['waiver_id']] and not wn[w['waiver_id']]]
    if lost:
        L.append('- Waivers that matched the old build but not the new one:')
        L += [f"  - {w['subject_key']} ({w['waiver_id'][:8]})" for w in lost]
    stale = [w for w in ws if not wo[w['waiver_id']] and not wn[w['waiver_id']]]
    if stale:
        L.append(f"- Waivers matching neither build (already stale): {', '.join(w['subject_key'] for w in stale[:15])}")
    nw = [f for f in ng['erc']['findings'] if f['severity'] in ('error', 'warning')
          and f['evidence_hash'] not in {w['evidence_hash'] for w in ws} and f['subject_key'] not in {w['subject_key'] for w in ws}]
    L += [f"- Error/warning findings in the new build with no waiver: {len(nw)}"] + [f"  - {f['severity']} {f['subject_key']}: {f['detail'][:140]}" for f in nw[:20]]
    L += ['', '## Sign-offs', '', f"{len(signoffs)} sign-off rows in signoffs.csv. Sign-offs are per build and are not carried to a new build." if signoffs else 'signoffs.csv has no sign-offs.', '']
    return '\n'.join(L)


# ---------------------------------------------------------------------------------------- main
def run(bundle, append=False, out=None, quiet=False):
    bundle = Path(bundle)
    bg = bundle / 'board-graph'
    bp = bg / 'builds.json'
    existing = json.loads(bp.read_text(encoding='utf-8')) if bp.is_file() else []
    if existing and any((b.get('graph') or {}).get('domain') not in (None, 'pcb') for b in existing):
        raise SystemExit(f'{bp} holds panel builds; pcb_graph.py writes PCB bundles only')
    prev = max(existing, key=lambda b: b['build_no']) if existing else None
    new = build(bundle, prev)
    bg.mkdir(exist_ok=True)
    s = new['graph']['summary']; e = new['summary']['erc']
    line = (f"{bundle.name}: build {new['build_no']}, {s['components']} parts, {s['nets']} nets, {s['pin_instances']} pins, "
            f"findings {e['error']} error / {e['warning']} warning / {e['info']} info, {new['graph']['completeness']}")
    if out:
        target = Path(out); target.write_text(json.dumps([new], indent=1, ensure_ascii=False), encoding='utf-8')
    elif not existing:
        target = bp; target.write_text(json.dumps([new], indent=1, ensure_ascii=False), encoding='utf-8')
    elif append:
        target = bp; target.write_text(json.dumps(existing + [new], indent=1, ensure_ascii=False), encoding='utf-8')
    else:
        target = bg / 'plugin_build.json'; target.write_text(json.dumps([new], indent=1, ensure_ascii=False), encoding='utf-8')
    rep = None
    if prev:
        rep = bg / 'plugin_build_compare.md'
        rep.write_text(compare(prev, new, waivers(bg), read_csv(bg / 'signoffs.csv')), encoding='utf-8')
    if not quiet:
        print(line)
        print(f'  wrote {target}' + (f' and {rep}' if rep else ''))
    return new, target, rep


if __name__ == '__main__':
    args = sys.argv[1:]
    append = '--append' in args; quiet = '--quiet' in args
    out = None
    if '--out' in args:
        i = args.index('--out'); out = args[i + 1]; del args[i:i + 2]
    bundles = [a for a in args if not a.startswith('--')]
    if not bundles:
        raise SystemExit(__doc__)
    if out and len(bundles) > 1:
        raise SystemExit('--out takes one bundle')
    for b in bundles:
        run(b, append=append, out=out, quiet=quiet)
