"""Board graph (builds.json) for a PCB bundle: Altium .SchDoc sheets + netlist + BOM -> board-graph/1 (domain pcb).

    python pcb_graph.py <bundle> [<bundle> ...] [--board <name>] [--append] [--out <file>] [--quiet]

A bundle is a folder holding the board's .SchDoc sheets and, optionally, its exported netlist (.NET),
its BOM (.xlsx/.xlsm/.csv) and the schematic PDF. Which files belong to the board:
  - <bundle>/job.json written by panel-setup (intake.py --write-job) has a "boards" entry: its schdoc,
    netlist, bom and schematic_pdf paths are used. With more than one board, pick one with --board.
  - no job.json, or one without boards: the files in <bundle>/files/ (else the bundle folder), by extension.
The PDF is listed as a member but not read. Only the .SchDoc sheets are required: without a netlist the
nets come from the sheets, without a BOM the part numbers come from the sheets' parameters, and the
cross-checks that need the missing file are listed in graph.cross_checks.skipped.

What it does, per bundle:
  1. Reads the .SchDoc sheets (altium.read_board) for parts, parameters, pin names and ERC pin types,
     and joins them into nets the way Altium does.
  2. Reads the netlist, when there is one. The netlist is then the connectivity of record: nets, names and members come from it.
     Every net whose pin set differs between the SchDoc and the netlist is recorded (error).
  3. Reads the BOM, when there is one, and matches it to the parts by designator. Parts not in the BOM, BOM designators
     not drawn, part numbers that differ between the BOM and the SchDoc, and quantities that do not
     match the designator count are recorded.
  4. Classifies nets (ground, power with nominal voltage, bus) and applies engineer-confirmed PCB-coil
     annotations (board-graph/net_annotations.csv).
  5. Writes one build in the board-graph/1 shape (graph.domain 'pcb') the board viewer and shared_analyses.py read. The
     SchDoc/netlist/BOM disagreements go in graph.cross_checks; erc.findings is left empty, because
     design findings are a separate step.

Where it writes:
  - No board-graph/builds.json yet: writes it, with this build as build 1.
  - builds.json exists: never touched unless --append is given. The new build (numbered after the last
    one) is written to board-graph/plugin_build.json, and board-graph/plugin_build_compare.md compares
    it with the latest existing build: parts, nets, net membership, pin types and net classes.
  - --append: adds the new build to the end of builds.json. Earlier builds are kept as they are.
Waivers, sign-offs, proposals, net annotations and attestations are only read (annotations), never written.

Needs Python 3.9+ and openpyxl (for .xlsx BOMs).
"""
import collections, csv, glob, hashlib, json, os, re, sys, uuid
from datetime import datetime, timezone
from pathlib import Path

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import altium                          # noqa: E402
for _p in (Path(HERE) / 'boardgraph', Path(HERE)):   # boardgraph/ beside this file, or copied flat next to it
    if str(_p) not in sys.path:
        sys.path.insert(0, str(_p))
import bgcore                          # noqa: E402
from bom import parse_bom              # noqa: E402

csv.field_size_limit(10**9)
SCHEMA = bgcore.SCHEMA                 # board-graph/1 (builds before 0.17.0 say board-graph/0, same core, no domain)
BUILDER = 'panel-review pcb_graph/1'
NS = uuid.UUID('0b5d7a51-6c1e-4f53-9a43-3f1f6a0e2c77')
ELECTRICAL = {'0': 'Input', '1': 'IO', '2': 'Output', '3': 'OpenCollector', '4': 'Passive', '5': 'HiZ',
              '6': 'OpenEmitter', '7': 'Power'}
ELEMENT = {'test_point': 'testpoint'}          # altium.category -> board-graph element_type spelling
PASSIVE = {'resistor', 'capacitor', 'inductor', 'ferrite'}
MECHANICAL = {'testpoint', 'fiducial', 'mounting_hole', 'board', 'connector'}
BUS_TOKENS = {'SDA', 'SCL', 'MOSI', 'MISO', 'SCK', 'SCLK', 'SDI', 'SDO', 'COPI', 'CIPO', 'CANH', 'CANL'}
BUS_PREFIX = re.compile(r'^(UART|USART|I2C|SPI|USB)\d*$')       # UART2_RX, BLE_UART_TX_A, USB_P
CONTROL_TOKENS = {'EN', 'DIS', 'DISCH', 'DET', 'CTRL', 'PG', 'PGOOD', 'OK', 'FAULT', 'FLT', 'SENSE', 'SEL', 'MON'}
RAIL_NAME = re.compile(r'^[+-]?(VCC|VDD|VEE|VBATT|VBAT|VBUS|VIN|VREF|AVCC|AVDD|DVCC|DVDD|VDDA|VDDIO|VCCIO|VCCA|VSYS|VPP|VLED)'
                       r'(?![A-Z])', re.I)
GROUND = re.compile(r'^(.*[_-])?(GND|AGND|DGND|PGND|SGND|GNDA|GNDD|VSS|VSSA|0V|EARTH|CHASSIS|SHIELD)([_-].*)?$', re.I)
VOLT = re.compile(r'(?<![\w.])\+?-?(\d+(?:\.\d+)?)V(\d+)?(?:DC|AC)?(?![A-Za-z0-9])|(?<![\w.])\+?(\d+)V(\d+)(?=_|$)', re.I)
DNI = altium.DEFAULT_DNI
SEV_ORDER = ('error', 'warning', 'info')


# ---------------------------------------------------------------------------------------- helpers
def canon_hash(obj):
    return bgcore.canon_hash(obj)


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
def job_members(bundle, board=None):
    """(members, job board name, number of job boards) from <bundle>/job.json's "boards" entry, or
    (None, None, 0) when there is no job.json with boards. Paths in job.json are relative to the bundle."""
    jf = bundle / 'job.json'
    boards = (json.loads(jf.read_text(encoding='utf-8')).get('boards') or {}) if jf.is_file() else {}
    if not boards:
        if board:
            raise SystemExit(f'{bundle.name}: --board {board} given, but there is no job.json with boards; run panel-setup first')
        return None, None, 0
    if board is None:
        if len(boards) > 1:
            raise SystemExit(f'{bundle.name}: job.json has {len(boards)} boards ({", ".join(boards)}); pick one with --board')
        board = next(iter(boards))
    if board not in boards:
        raise SystemExit(f'{bundle.name}: job.json has no board {board!r} (it has {", ".join(boards)})')
    B = boards[board]
    path = lambda r: bundle / r if r else None
    sch = [Path(f) for f in altium.schdoc_files(B.get('schdoc') or [], lambda r: str(bundle / r))]   # a list, or {"folder", "glob"}
    missing = [p for p in sch + [path(B.get(k)) for k in ('netlist', 'bom', 'schematic_pdf', 'project')] if p and not p.is_file()]
    if missing:
        raise SystemExit(f'{bundle.name}: job.json board {board} lists files that are not there: '
                         + ', '.join(p.relative_to(bundle).as_posix() for p in missing) + '; run panel-setup again')
    M = dict(root=bundle, schdoc=sch, netlist=path(B.get('netlist')), bom=path(B.get('bom')),
             pdf=[path(B['schematic_pdf'])] if B.get('schematic_pdf') else [], prjpcb=path(B.get('project')),
             extra_netlists=[], extra_boms=[], net_scope=B.get('net_scope'))
    return M, board, len(boards)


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


def schdoc_extras(files, chan_fmt=None):
    """Per component: params, lib_ref, description, footprint, kind, sheet; per (ref, pin): ERC type
    ('Input' when Altium omitted the key, marked default) and pin name. Same part/display-mode and
    multichannel rules as altium.read_board."""
    comps, pins = {}, {}
    recs = {fn: altium.records(fn) for fn in files}
    instances, _placed = altium.channels(recs)
    for fn, chan in instances:
        sh = os.path.splitext(os.path.basename(fn))[0]
        R = recs[fn]
        cref = lambda d: altium.channel_ref(d, chan, chan_fmt) if d else d
        byidx = {i - 1: r for i, r in enumerate(R)}
        des = {r.get('OWNERINDEX'): text(r, 'TEXT') for r in R if r.get('RECORD') == '34'}
        live = {}
        for i, r in byidx.items():
            if r.get('RECORD') != '1':
                continue
            ref = cref((des.get(str(i)) or '').strip().lstrip('!'))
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
                    ref = cref((des.get(r['OWNERINDEX']) or '').strip().lstrip('!'))
                    if ref in comps and r.get('NAME'):
                        comps[ref]['params'].setdefault(r['NAME'], text(r, 'TEXT'))
                        if r.get('ISHIDDEN') == 'T':               # not on the printed schematic
                            comps[ref].setdefault('hidden', set()).add(r['NAME'])
            elif r.get('RECORD') == '44':
                impl_owner[i] = r.get('OWNERINDEX')
        for i, r in byidx.items():
            if r.get('RECORD') == '45' and r.get('MODELTYPE') == 'PCBLIB':
                comp_idx = impl_owner.get(int(r.get('OWNERINDEX', -2)))
                ref = cref((des.get(comp_idx) or '').strip().lstrip('!')) if comp_idx is not None else ''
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
    toks = set(re.split(r'[_\-./\s]+', n.upper()))
    if toks & CONTROL_TOKENS:                    # VBUS_EN_SINK, 12V_PG: a control signal named after a rail
        m = None
    else:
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
    if RAIL_NAME.match(n) and not toks & CONTROL_TOKENS:
        return 'power', None, 'rule:power_rail_name', None
    if toks & BUS_TOKENS or any(BUS_PREFIX.match(t) for t in toks):
        return 'bus', None, 'rule:bus', None
    return None, None, None, None


def active_low(name):
    """Only explicit marks: an Altium overbar (backslash after a letter), a leading ~ ! or /, or a
    trailing #. Suffixes such as _N or _L are too often 'negative' or 'left' to count."""
    return bool(re.search(r'\\|^[~!/]|#$', name or ''))


def schdoc_nets(groups):
    """{net name: {'REF:pin'}} from altium.read_board groups, named as Altium's netlist does on the reference
    bundles: power port, else net label, else port, else sheet entry; when that tier holds two or more
    different names, the default Net<REF>_<pin> (first pin in natural order). A lone pin is a net only when
    a wire, label or port touches it (a bare unconnected pin is not)."""
    out = {}
    for g in groups:
        if len(g['pins']) < 2 and not g.get('wired'):
            continue
        name = None
        for kind in ('power', 'label', 'port', 'entry'):
            got = sorted({n for k, n in g['names'] if k == kind and n})
            if got:
                name = got[0] if len(got) == 1 else None
                break
        if not name:
            ref, pin = sorted(g['pins'], key=lambda rp: (natural(rp[0]), natural(rp[1] or '')))[0]
            name = f'Net{ref}_{pin}'
        base, i = name, 2
        while name in out:
            name = f'{base}#{i}'; i += 1
        out[name] = {f'{r}:{p}' for r, p in g['pins']}
    return out


def schdoc_net_list(groups):
    return [dict(id=altium.net_name(g['names'], g['pins']), signals=[altium.net_name(g['names'], g['pins'])],
                 pins={f'{r}:{p}' for r, p in g['pins']}) for g in groups]


def read_sheets(files, scope=None, nl=None, chan_fmt=None):
    """altium.read_board with the net identifier scope to use, plus a note on how it was chosen.
    scope given (job.json "net_scope"): used as it is. Otherwise Altium's Automatic rule; the project's own
    setting (a .PrjPcb option) can override that rule, so when the netlist disagrees with the sheets under
    it, the other scopes are tried and the one whose nets match the netlist best is kept."""
    got = altium.read_board(files, scope, chan_fmt)
    if scope or not nl:
        return (*got, f'net scope {got[4]} (' + ('job.json net_scope)' if scope else "Altium's Automatic rule)"))
    auto = got[4]
    miss = lambda g: len(altium.netlist_mismatch(schdoc_net_list(g[2]), nl))
    best, best_n = got, miss(got)
    if best_n:
        for sc in ('global', 'flat', 'hierarchical'):
            if sc == auto: continue
            alt = altium.read_board(files, sc, chan_fmt); n = miss(alt)
            if n < best_n: best, best_n = alt, n
    if best[4] == auto:
        return (*best, f"net scope {auto} (Altium's Automatic rule)")
    return (*best, f"net scope {best[4]}: the netlist matches the sheets best with it ({best_n} net(s) differ, "
                   f"{miss(got)} under Altium's Automatic rule, {auto}); the project probably sets it. "
                   f'Set "net_scope" on the board in job.json to fix it')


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


# ---------------------------------------------------------------------------------------- build
def build(bundle, prev=None, created_at=None, members=None, board=None):
    """members: job_members' file roles (default: find_members); board: the board name for a new board."""
    bundle = Path(bundle)
    M = members or find_members(bundle)
    if not M['schdoc']:
        raise SystemExit(f'{bundle.name}: no .SchDoc files in {M["root"]}')
    bg = bundle / 'board-graph'
    F = Findings()
    files = [str(p) for p in M['schdoc']]

    # 1 SchDoc, 2 netlist (optional): the netlist is the connectivity of record when present, else the SchDoc nets
    skipped = []
    nl = None
    if M['netlist']:
        nl = altium.read_netlist(str(M['netlist']))
        if not nl:
            raise SystemExit(f'{bundle.name}: {M["netlist"].name} is not an Altium netlist this reader knows')
    chan_fmt = altium.channel_format(M.get('prjpcb'))
    s_comps, _pin_names, s_groups, issues, scope, scope_note = read_sheets(files, M.get('net_scope'), nl, chan_fmt)
    extras, sch_pins = schdoc_extras(files, chan_fmt)
    s_nets = schdoc_net_list(s_groups)
    if not M['netlist']:
        nl = schdoc_nets(s_groups)
        skipped.append('netlist: no .NET in the bundle; nets come from the .SchDoc sheets and are not cross-checked')
    for m in (altium.netlist_mismatch(s_nets, nl) if M['netlist'] else []):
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

    # 3 BOM (optional): when absent, the BOM lines come from the SchDoc part parameters (altium.board_bom)
    if M['bom']:
        bom_rows = parse_bom(str(M['bom']), columns=None, sheet=None, header_row=None)
    else:
        bom_rows = altium.board_bom(s_comps)[0]
        skipped.append('bom: no BOM file in the bundle; part numbers and BOM lines come from the .SchDoc parameters, BOM cross-checks not run')
    bom_by_ref = {}
    for r in bom_rows:
        for d in r['designations']:
            bom_by_ref[d.lstrip('!')] = r
        if M['bom'] and r.get('qty_mismatch'):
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
        dni_text = bool(re.search(DNI, comment or '', re.I))
        hidden_dni = dni_text and 'Comment' in x.get('hidden', ())  # a hidden Comment the print does not show
        is_dnp = dni_text and not hidden_dni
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
        if M['bom'] and b and sch_pn and b['pn'] and re.sub(r'[\s-]', '', b['pn']).lower() != re.sub(r'[\s-]', '', sch_pn).lower():
            F.add('bom_part_number_differs', 'warning',
                  f"{r}: BOM line {b['pos']} says {b['pn']}, the schematic part says {sch_pn}.",
                  f'ref={r}', dict(refs=[r], bom=b['pn'], schdoc=sch_pn), ref=r, mpn=b['pn'])
        if status == 'missing':
            kind = f" (schematic part kind: {altium.KIND[x['kind']]})" if x['kind'] in altium.NO_BOM_KINDS else ''
            F.add('bom_omission', 'info', f'{r} ({sch_pn}) is not a BOM part: no BOM line for this designator{kind}.',
                  f'ref={r}', dict(refs=[r]), ref=r)
        if hidden_dni:
            shown = p.get('Manufacturer Part Number') or p.get('Value')
            F.add('dnp_comment_hidden', 'info',
                  f"{r} has a hidden Comment '{comment}' that the printed schematic does not show"
                  f"{' (it shows ' + shown + ')' if shown else ''}; read as fitted"
                  f"{' (BOM line ' + str(b['pos']) + ' lists it)' if b else ''}. Confirm with the designer whether it is fitted.",
                  f'ref={r}', dict(refs=[r], comment=comment, bom_line=b['pos'] if b else None), ref=r)
        if M['bom'] and b and is_dnp:
            F.add('bom_lists_dnp_part', 'warning', f"{r} is marked do-not-install on the schematic ({comment}) but BOM line {b['pos']} lists it.",
                  f'ref={r}', dict(refs=[r], bom_line=b['pos']), ref=r)
    drawn = set(extras)
    for d, b in sorted(bom_by_ref.items(), key=lambda kv: natural(kv[0])):
        if M['bom'] and d not in drawn:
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

    for r, c in comps.items():                      # symbol pins with no net
        used = {p for p, _ in pins_by_ref[r]}
        c['unconnected_pins'] = sorted((p for (rr, p) in sch_pins if rr == r and p not in used), key=natural)
    cross = sorted(F.items, key=lambda f: (SEV_ORDER.index(f['severity']) if f['severity'] in SEV_ORDER else 9, f['rule'], f['subject_key']))
    by_sev = collections.Counter(f['severity'] for f in cross)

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
    for role, ps in (('netlist', [M['netlist']] if M['netlist'] else []), ('bill_of_materials', [M['bom']] if M['bom'] else []),
                     ('schematic', M['schdoc']), ('schematic_pdf', M['pdf']), ('prjpcb', [M['prjpcb']] if M['prjpcb'] else [])):
        for p in ps:
            members.append(dict(name=p.name, role=role, size=p.stat().st_size, sha256=sha256_file(p)))
    digest = canon_hash(sorted((m['name'], m['sha256']) for m in members))
    prev_sources = (prev or {}).get('sources') or {}
    board = ((prev or {}).get('graph') or {}).get('board') or board or bundle.name
    bundle_id = prev_sources.get('bundle_id') or str(uuid.uuid5(NS, bundle.name if board == bundle.name else f'{bundle.name}/{board}'))
    build_no = (prev or {}).get('build_no', 0) + 1
    incomplete = any(f['rule'] in ('netlist_schdoc_mismatch', 'netlist_part_not_in_schdoc') or f['rule'].startswith('schdoc_unsupported')
                     for f in cross)
    created_at = created_at or datetime.now(timezone.utc).isoformat()
    graph = dict(
        board=board, build=build_no, domain='pcb', mode='hookup', schema_version=SCHEMA, completeness='incomplete' if incomplete else 'complete',
        components=comp_list, pins=pins, nets=list(nets.values()),
        erc=dict(count=0, findings=[], by_severity={s: 0 for s in SEV_ORDER}, finding_inputs={},
                 note='Design findings are not computed when the graph is built; they are a separate step.'),
        cross_checks=dict(count=len(cross), items=cross, skipped=skipped, by_severity={s: by_sev.get(s, 0) for s in SEV_ORDER}, inputs=F.inputs),
        summary=summary, insights=insights, spice=None, spice_validation=None,
        datasheet_coverage=dict(scope='hookup', required=0, found_required=0, found={}, missing={}, skipped=[], complete=None,
                                note='Not computed by pcb_graph.py: datasheet checks run in the review stages.'),
        unconnected_schematic_components=unconnected_sch,
        provenance=dict(schema='provenance/1', digest=digest, members=[{k: m[k] for k in ('name', 'role', 'sha256')} for m in members]),
        conventions=dict(
            scope='Schematic-domain only: no SI, PDN impedance/IR-drop, DRC/DFM, thermal or EMI.',
            schema=f'{SCHEMA} - DB-free, per-board, schematic-domain (graph.domain pcb); written by the panel-review plugin (pcb_graph.py).',
            sources=('Nets and members from the exported netlist' if M['netlist'] else 'Nets and members from the .SchDoc sheets (no netlist in the bundle)')
                    + '; pin names, ERC pin types, parameters and footprints from the .SchDoc sheets; '
                    + ('part numbers from the BOM by designator.' if M['bom'] else 'part numbers from the .SchDoc Manufacturer Part Number parameters (no BOM in the bundle).'),
            not_computed='Design findings (erc.findings), datasheet checks, part-library models, SPICE.',
            read_these_attributes_not_heuristics={
                'pin.polarity': 'anode|cathode|unknown (diodes/LEDs only), from the pin name. null on other parts.',
                'absent values': "null, never ''.",
                'net.pcb_inductor': 'present ONLY on a net an engineer confirmed is a PCB-trace coil (board-graph/net_annotations.csv). Its member pins are on the coil, not tied together.',
                'component.model_status': 'passive|mechanical|dnp|none.',
                'component.dnp / dnp_source': 'true = Do Not Install (a visible schematic Comment matches DNI/DNP/DNF/NOT FITTED/NO POP; a hidden one is a dnp_comment_hidden note).',
                'component.bom_status': 'present|dnp|exempt (test points, fiducials, holes, board, no-BOM kinds)|missing.',
                'pin.electrical / electrical_source': ".SchDoc type; 'default' = key omitted by Altium (inferred Input) - treat cautiously.",
                'net.net_class / net_class_source / voltage': 'power|ground|bus|null; rails carry nominal V parsed from the name.',
                'erc.findings[].subject_key / evidence_hash': 'subject_key = <rule>:<subject>, what a waiver names; evidence_hash = sha256 of {rule, subject, inputs} (inputs in erc.finding_inputs).'}),
    )
    out = dict(
        build_id=str(uuid.uuid5(NS, f'{bundle_id}/{digest}/{build_no}')), build_no=build_no, schema_version=SCHEMA, mode='hookup',
        incomplete=incomplete, graph=graph, compact=None,
        summary=dict(erc={s: 0 for s in SEV_ORDER}, cross_checks={s: by_sev.get(s, 0) for s in SEV_ORDER}, nets=summary['nets'], components=summary['components'],
                     pin_instances=summary['pin_instances'], completeness=graph['completeness'],
                     net_class_counts=summary['net_class_counts'], bom_lines_matched=summary['bom_lines_matched']),
        sources=dict(board=board, bundle_id=bundle_id, members=members, variant=None,
                     versions=dict(builder=BUILDER, schema=SCHEMA, net_scope=scope, net_scope_note=scope_note)),
        created_at=created_at)
    return out


# ---------------------------------------------------------------------------------------- compare
def compare(old, new):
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
    oc_ = og.get('cross_checks') or {}
    L += ['## Cross-checks (SchDoc vs netlist vs BOM)', '',
          f"- New build: {len(ng['cross_checks']['items'])} items {ng['cross_checks']['by_severity']}"]
    L += [f"  - {f['severity']} {f['subject_key']}: {f['detail'][:140]}" for f in ng['cross_checks']['items'][:30]]
    L += ['', 'Design findings and waivers are not part of the graph build and are not compared here.', '']
    return '\n'.join(L)


# ---------------------------------------------------------------------------------------- main
def pick_prev(existing, job_board, job_boards=1):
    """The build a new one follows: the latest build of the same board. Matched by name; and when job.json
    has one board and builds.json holds builds of exactly one board under another name (or there is no
    job.json), that board is taken to be the same one and keeps its builds.json name."""
    if not existing:
        return None
    names = {(b.get('graph') or {}).get('board') for b in existing}
    same = [b for b in existing if (b.get('graph') or {}).get('board') == job_board]
    if not same and (job_board is None or job_boards == 1 and len(names) == 1):
        same = existing
    return max(same, key=lambda b: b['build_no']) if same else None


def run(bundle, append=False, out=None, quiet=False, board=None):
    bundle = Path(bundle).resolve()
    bg = bundle / 'board-graph'
    bp = bg / 'builds.json'
    existing = json.loads(bp.read_text(encoding='utf-8')) if bp.is_file() else []
    if existing and any((b.get('graph') or {}).get('domain') not in (None, 'pcb') for b in existing):
        raise SystemExit(f'{bp} holds panel builds; pcb_graph.py writes PCB bundles only')
    M, job_board, job_boards = job_members(bundle, board)
    prev = pick_prev(existing, job_board, job_boards)
    new = build(bundle, prev, members=M, board=job_board)
    bg.mkdir(exist_ok=True)
    s = new['graph']['summary']; e = new['summary']['cross_checks']
    line = (f"{bundle.name}: build {new['build_no']}, {s['components']} parts, {s['nets']} nets, {s['pin_instances']} pins, "
            f"cross-checks {e['error']} error / {e['warning']} warning / {e['info']} info, {new['graph']['completeness']}")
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
        rep.write_text(compare(prev, new), encoding='utf-8')
    if not quiet:
        print(line)
        if 'netlist matches' in (new['sources']['versions'].get('net_scope_note') or ''):
            print('  ' + new['sources']['versions']['net_scope_note'])
        print(f'  wrote {target}' + (f' and {rep}' if rep else ''))
    return new, target, rep


if __name__ == '__main__':
    args = sys.argv[1:]
    if '--job-json' in args:
        raise SystemExit('--job-json is gone: run panel-setup on the bundle (intake.py --folder, then --write-job); '
                         'it writes job.json with the board, and this script reads it')
    append = '--append' in args; quiet = '--quiet' in args
    out = board = None
    if '--out' in args:
        i = args.index('--out'); out = args[i + 1]; del args[i:i + 2]
    if '--board' in args:
        i = args.index('--board'); board = args[i + 1]; del args[i:i + 2]
    bundles = [a for a in args if not a.startswith('--')]
    if not bundles:
        raise SystemExit(__doc__)
    if (out or board) and len(bundles) > 1:
        raise SystemExit('--out and --board take one bundle')
    for b in bundles:
        run(b, append=append, out=out, quiet=quiet, board=board)
