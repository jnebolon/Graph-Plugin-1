"""Design findings for PCB board graphs (Phase 1: from the graph alone, no datasheets).

    python -I pcb_checks.py <bundle-or-folder> [...] [--rollup <file.csv>] [--quiet]

A bundle is a folder with board-graph/builds.json holding PCB builds (a folder is searched up to three
levels down; panel builds are skipped). For each board in builds.json the latest build is checked.

It reads only. It never writes builds.json, waivers.csv, signoffs.csv or any other board-graph record.
It writes, per bundle:
  - board-graph/findings.json   the findings of the latest build of each board (replaced on every run)
  - board-graph/design_checks.csv   the same findings as a table
With --rollup, one CSV with every bundle's findings.

Findings have the erc.findings shape (rule, severity, detail, ref/net/lib_ref/mpn/bom_line, subject_key,
evidence_hash) plus category, basis and status, so waivers written for erc.findings match them. Waivers
(board-graph/waivers.csv, not revoked) are applied by evidence hash, then by subject key; a waived finding
stays in the file with waived=true and its waiver id.

Where findings come from:
  - cross-checks: the build's graph.cross_checks (SchDoc vs netlist vs BOM) become findings, keeping
    their subject key and evidence hash.
  - graph rules: computed here from the board-graph core (components, pins, nets).
  - carried: a build written before this rule set (with its own erc.findings) keeps the findings of
    rules this script does not compute, marked source=build, so nothing is lost.
  - layout: when the board's Altium .PcbDoc is found (job.json board "pcbdoc", else the one .PcbDoc beside
    the "project"), its pads are compared with the graph's nets (pcb_layout_net_differs), and the Design
    Rule Check report's short-circuit lines (job.json "drc", else "Design Rule Check*.drc" or .html near the
    project) are judged against the layout's nets and hole plating (drc_short_circuit). A graph finding on
    a part or net the layout reads differently is marked layout_conflict, with a note in its detail.
Datasheet rules (supply limits, control pins, required pins, setting resistors) are not computed here.
"""
import collections, csv, json, os, re, sys
from datetime import datetime, timezone
from pathlib import Path

HERE = Path(os.path.abspath(__file__)).parent
for _p in (HERE / 'boardgraph', HERE):          # boardgraph/ beside this file, or copied flat next to it
    if str(_p) not in sys.path:
        sys.path.insert(0, str(_p))
import bgcore  # noqa: E402
from bgcore import canon_hash  # noqa: E402  (used below and by other scripts)

csv.field_size_limit(10**9)
RULESET = 'pcb_checks/1'
SCHEMA = 'board-findings/1'
SEV_ORDER = ('error', 'warning', 'info')
SKIP_DIRS = bgcore.SKIP_DIRS

PASSIVE = {'resistor', 'capacitor', 'inductor', 'ferrite'}
MECHANICAL = {'testpoint', 'fiducial', 'mounting_hole', 'board', 'connector'}
SERIES_2PIN = {'resistor', 'inductor', 'ferrite'}
ACTIVE = {'ic', 'transistor', 'diode', 'led', 'regulator', 'crystal', 'oscillator', 'relay', 'optocoupler'}
OPEN_DRAIN_NAMES = re.compile(r'^(SDA|SCL|PG\d*|PGOOD\d*|POWER_?GOOD|nPG|SMBALERT|ALERT)$', re.I)
CONTROL_PIN = re.compile(r'^[~!/]?(N_?|X)?(RST|RESET|MCLR|NRST|EN|ENABLE|CE|SHDN|SD|SLEEP|NSLEEP|STBY|STANDBY|PD|PWDN|OE)'
                         r'(_?N|B|#)?$', re.I)
MECH_TEXT = re.compile(r'\b(CLIP|HOLDER|SHIELD|STANDOFF|SPACER|HEAT ?SINK|BRACKET|JUMPER|SHUNT)\b', re.I)
PROTECTION = re.compile(r'\b(TVS|ESD|TRANSIENT|SUPPRESS\w*|PROTECTION|CLAMP)\b', re.I)
PROTECTION_PN = re.compile(r'^(SP05|SP0|PESD|TPD\d|ESD\d|SMAJ|SMBJ|SMCJ|P6KE|P4SMA|PRTR|USBLC|RCLAMP|SRV05|SMF\d|CDSOT|TVS)', re.I)
VOLT = re.compile(r'(?<![\w.])(\d+(?:\.\d+)?)\s?(K?)V(?:DC|AC)?\b', re.I)
VOLT_RANGE = re.compile(r'\d+(?:\.\d+)?\s?V?\s?(~|to|-)\s?\d+(?:\.\d+)?\s?V', re.I)
DIELECTRIC = re.compile(r'\b(C0G|NP0|X5R|X6S|X7R|X7S|X7T|X8R|Y5V|Z5U)\b', re.I)
TANTALUM = re.compile(r'\b(TANT\w*|TANTALUM)\b|^(T49|TAJ|TPS[A-Z]|TR3|T52|T520|T491|F93|F95|293D|TMCM)', re.I)
ELECTROLYTIC = re.compile(r'\b(ELECTROLYTIC|ALUM\w*|POLYMER|ELEC)\b', re.I)
DIGITAL_PAIR = [  # (positive suffix, negative suffix) on net names
    (re.compile(r'^(.*?)(D\+|DP|_P|P)$', re.I), re.compile(r'^(.*?)(D-|DM|_N|N)$', re.I)),
]
PIN_POS = re.compile(r'^(D\+|DP|USB_?DP|USB_?D\+|CANH|TXP|RXP|TD\+|RD\+|[A-Z]+_P)$', re.I)
PIN_NEG = re.compile(r'^(D-|DM|USB_?DM|USB_?D-|CANL|TXN|RXN|TD-|RD-|[A-Z]+_N)$', re.I)
CAT = {  # rule -> (category, basis)
    'netlist_schdoc_mismatch': ('Build completeness', 'SchDoc sheets vs exported netlist'),
    'netlist_part_not_in_schdoc': ('Build completeness', 'SchDoc sheets vs exported netlist'),
    'schdoc_unsupported_feature': ('Build completeness', 'SchDoc reader limits'),
    'schdoc_sheet_entry_unlinked': ('Build completeness', 'SchDoc reader limits'),
    'preflight_ref_unannotated': ('Drawings & BOM', 'designator annotation'),
    'bom_designator_not_in_schematic': ('Drawings & BOM', 'BOM vs schematic'),
    'bom_part_number_differs': ('Drawings & BOM', 'BOM vs schematic'),
    'bom_quantity_mismatch': ('Drawings & BOM', 'BOM vs schematic'),
    'bom_lists_dnp_part': ('Drawings & BOM', 'BOM vs schematic'),
    'dnp_comment_hidden': ('Drawings & BOM', 'BOM vs schematic'),
    'bom_omission': ('Drawings & BOM', 'BOM vs schematic'),
    'bom_description_conflict': ('Drawings & BOM', 'BOM description'),
    'net_annotation_stale': ('Drawings & BOM', 'engineer net annotations'),
    'single_pin_net': ('Connectivity', 'graph'),
    'single_live_pin_net': ('Connectivity', 'graph'),
    'component_pins_single_net': ('Connectivity', 'graph'),
    'component_across_pcb_inductor': ('Connectivity', 'graph + net annotation'),
    'unconnected_symbol_pins': ('Connectivity', 'graph'),
    'inconsistent_pin_type_across_instances': ('Connectivity', 'SchDoc pin types'),
    'open_drain_no_pullup': ('Signals', 'graph trace'),
    'open_drain_pullup_offboard': ('Signals', 'graph trace'),
    'control_pin_only_external': ('Signals', 'graph trace'),
    'diff_pair_polarity': ('Signals', 'net and pin names'),
    'power_pin_on_unclassified_net': ('Power & protection', 'SchDoc pin types + net names'),
    'cap_rating_below_rail': ('Power & protection', 'BOM description + rail voltage'),
    'diode_polarity_unknown': ('Power & protection', 'pin names'),
    'protection_not_referenced': ('Power & protection', 'graph'),
    'schdoc_label_named_like_power_port': ('Build completeness', 'SchDoc reader limits'),
    'pcb_layout_net_differs': ('Build completeness', 'SchDoc reading vs PcbDoc pads'),
    'drc_short_circuit': ('Layout', 'Altium DRC report vs PcbDoc nets and plating'),
}
LAYOUT_RULES = {'pcb_layout_net_differs', 'drc_short_circuit'}
GRAPH_RULES = {r for r in CAT} - {'netlist_schdoc_mismatch', 'netlist_part_not_in_schdoc', 'schdoc_unsupported_feature',
                                  'schdoc_sheet_entry_unlinked', 'preflight_ref_unannotated', 'bom_designator_not_in_schematic',
                                  'bom_part_number_differs', 'bom_quantity_mismatch', 'bom_lists_dnp_part', 'bom_omission',
                                  'dnp_comment_hidden', 'net_annotation_stale', 'schdoc_label_named_like_power_port'} - LAYOUT_RULES
CROSS_SEVERITY = {'netlist_schdoc_mismatch': 'error', 'netlist_part_not_in_schdoc': 'error',
                  'schdoc_unsupported_feature': 'warning', 'schdoc_sheet_entry_unlinked': 'warning',
                  'preflight_ref_unannotated': 'info', 'bom_designator_not_in_schematic': 'warning',
                  'bom_part_number_differs': 'warning', 'bom_quantity_mismatch': 'warning', 'bom_lists_dnp_part': 'warning', 'dnp_comment_hidden': 'info',
                  'bom_omission': 'warning', 'net_annotation_stale': 'warning',
                  'schdoc_label_named_like_power_port': 'warning'}


def natural(s):
    return [int(t) if t.isdigit() else t.lower() for t in re.split(r'(\d+)', s or '')]


def ref_of(pid):
    return pid.split('::', 1)[1]


class Findings:
    def __init__(self):
        self.items, self.inputs = [], {}

    def add(self, rule, severity, detail, subject, inputs=None, **fields):
        """subject: 'ref=U3', 'net=SDA', 'mpn=X', 'pin=2;lib_ref=X', 'bom_line=4;kind=voltage'."""
        f = bgcore.finding(rule, severity, detail, subject, inputs, **fields)
        inputs = inputs or {}
        f['source'] = 'graph'
        self.items.append(f)
        if inputs:
            self.inputs[f['evidence_hash']] = inputs


# ---------------------------------------------------------------------------------------- context
class Ctx:
    def __init__(self, g):
        self.g = g
        self.comps = {c['label']: c for c in g['components']}
        self.nets = {n['id']: n for n in g['nets']}
        self.label = {n['id']: n['label'] for n in g['nets']}
        self.net_pins = collections.defaultdict(list)       # net id -> ['U1.3', ...]
        self.pins_by_ref = collections.defaultdict(list)    # ref -> [(pin, net id)]
        self.pin_attr = {}                                  # 'U1.3' -> pin record
        for p in g['pins']:
            r = ref_of(p['source'])
            key = f"{r}.{p['pin']}"
            self.net_pins[p['target']].append(key)
            self.pins_by_ref[r].append((p['pin'], p['target']))
            self.pin_attr[key] = p
        self.dnp = {r for r, c in self.comps.items() if c.get('dnp')}
        self.etype = {r: c['element_type'] for r, c in self.comps.items()}

    def cls(self, net):
        return (self.nets.get(net) or {}).get('net_class')

    def volt(self, net):
        n = self.nets.get(net) or {}
        if n.get('net_class') == 'ground':
            return 0.0
        return n.get('voltage')

    def pname(self, key):
        a = self.pin_attr.get(key) or {}
        return a.get('pin_name') or key.split('.', 1)[1]

    def show(self, key):
        r, p = key.split('.', 1)
        n = self.pname(key)
        return f'{r}.{p}' if n == p else f'{r}.{p} {n}'

    def trace(self, net):
        """Nets joined to `net` through 2-pin series parts (R, L, ferrite) whose far side is not a rail or
        ground; DNI parts are not traversed. Returns (group, pulled_to): pulled_to = rail/ground nets
        reached through a resistor."""
        group, pulled, todo = {net}, set(), [net]
        while todo:
            cur = todo.pop()
            for k in self.net_pins[cur]:
                r = k.split('.', 1)[0]
                if r in self.dnp or self.etype.get(r) not in SERIES_2PIN or len(self.pins_by_ref.get(r, ())) != 2:
                    continue
                far = [n for _, n in self.pins_by_ref[r] if n != cur]
                if not far:
                    continue
                if self.cls(far[0]) in ('power', 'ground'):
                    if self.etype[r] == 'resistor':
                        pulled.add(far[0])
                elif far[0] not in group:
                    group.add(far[0]); todo.append(far[0])
        return group, pulled


# ---------------------------------------------------------------------------------------- graph rules
def connectivity(F, X):
    for n, ps in X.net_pins.items():
        lab = X.label[n]
        refs = {p.split('.', 1)[0] for p in ps}
        if (X.nets[n].get('pcb_inductor')):
            continue
        if len(ps) == 1:
            r = ps[0].split('.', 1)[0]
            et = X.etype.get(r)
            if r in X.dnp:
                continue
            if et in ACTIVE or et in MECHANICAL:
                F.add('single_pin_net', 'info',
                      f"Net '{lab}' has one pin ({X.show(ps[0])}): an unused {et} pin with a wire stub or label. "
                      f"Confirm it is meant to be open.", f'net={lab}', dict(nets=[lab], pins=ps), net=lab)
            else:
                F.add('single_pin_net', 'warning',
                      f"Net '{lab}' has one pin ({X.show(ps[0])}): a {et or 'part'} end that goes nowhere.",
                      f'net={lab}', dict(nets=[lab], pins=ps), net=lab)
        else:
            live = sorted(refs - X.dnp, key=natural)
            if len(live) == 1 and len(refs) > 1 and X.cls(n) not in ('power', 'ground'):
                dead = sorted(refs & X.dnp, key=natural)
                F.add('single_live_pin_net', 'info',
                      f"Net '{lab}' has one fitted part ({live[0]}); the others on it ({', '.join(dead)}) are DNI, "
                      f"so on the built board it goes nowhere.", f'net={lab}', dict(nets=[lab], pins=sorted(ps)), net=lab)

    for r, ps in X.pins_by_ref.items():
        if r in X.dnp or len(ps) < 2:
            continue
        nets = {n for _, n in ps}
        if len(nets) != 1:
            continue
        n = next(iter(nets)); lab = X.label[n]; coil = X.nets[n].get('pcb_inductor')
        pl = sorted((f'{r}.{p}' for p, _ in ps), key=natural)
        et = X.etype.get(r)
        if coil:
            F.add('component_across_pcb_inductor', 'info',
                  f"{r} ({et}) is across a PCB coil (net '{lab}', engineer-confirmed annotation): the netlist joins the "
                  f"coil's ends, so this is not a short.", f'ref={r}', dict(nets=[lab], pins=pl), ref=r)
        elif et in ('testpoint', 'mounting_hole', 'fiducial'):
            continue
        elif et == 'connector' and X.cls(n) == 'ground':
            continue                                    # shield/mounting tabs all on ground
        elif MECH_TEXT.search(' '.join(filter(None, (X.comps[r].get('description'), X.comps[r].get('lib_ref'))))):
            continue                                    # a fuse clip, holder or shield: its pins are one part
        else:
            F.add('component_pins_single_net', 'warning',
                  f"{r} ({et}): every pin ({', '.join(pl)}) is on net '{lab}', so the part is shorted out. If the net is a "
                  f"PCB-trace coil, an engineer annotation (net_annotations.csv) records that and this becomes info.",
                  f'ref={r}', dict(nets=[lab], pins=pl), ref=r)

    for r, c in X.comps.items():
        un = c.get('unconnected_pins') or []
        if r in X.dnp or not un or c['element_type'] in MECHANICAL | PASSIVE:
            continue
        un = sorted({(u.get('pin') if isinstance(u, dict) else str(u)) for u in un}, key=natural)  # older builds: {pin, pin_name}
        F.add('unconnected_symbol_pins', 'info',
              f"{r} ({c.get('part_number') or c.get('lib_ref') or c['element_type']}): {len(un)} pin(s) not connected "
              f"to anything: {', '.join(un)}. Check each against the datasheet (no-connect, or must be tied).",
              f'ref={r}', dict(pins=[f'{r}.{p}' for p in un]), ref=r)

    by_lib = collections.defaultdict(lambda: collections.defaultdict(lambda: collections.defaultdict(list)))
    for key, a in X.pin_attr.items():
        r = key.split('.', 1)[0]
        lib = (X.comps.get(r) or {}).get('lib_ref')
        if lib and a.get('electrical') and a.get('electrical_source') == 'schematic':
            by_lib[lib][a['pin']][a['electrical']].append(r)
    for lib, pp in sorted(by_lib.items()):
        for p, types in sorted(pp.items(), key=lambda kv: natural(kv[0])):
            if len(types) > 1:
                desc = '; '.join(f"{t}: {', '.join(sorted(rs, key=natural))}" for t, rs in sorted(types.items()))
                F.add('inconsistent_pin_type_across_instances', 'warning',
                      f"Symbol '{lib}' pin {p} has a different pin type on different parts ({desc}); "
                      f"the symbols were edited apart, so ERC treats them differently.",
                      f'pin={p};lib_ref={lib}', dict(pins=sorted(f'{r}.{p}' for rs in types.values() for r in rs), library=[lib]),
                      lib_ref=lib)


def signals(F, X):
    rail = {n for n in X.nets if X.cls(n) == 'power'}
    done = set()
    for n in sorted(X.net_pins, key=lambda k: natural(X.label[k])):
        lab, ps = X.label[n], X.net_pins[n]
        od = [p for p in ps if p.split('.')[0] not in X.dnp and (
            (X.pin_attr.get(p) or {}).get('electrical') in ('OpenCollector', 'OpenEmitter')
            or OPEN_DRAIN_NAMES.match(X.pname(p)))]
        if not od and not OPEN_DRAIN_NAMES.match(lab.split('_')[-1] if lab else ''):
            continue
        if not od and not any(X.etype.get(p.split('.')[0]) == 'ic' for p in ps):
            continue
        if n in done or X.cls(n) in ('power', 'ground'):
            continue
        group, pulled = X.trace(n)
        done |= group
        if pulled & rail:
            continue
        gp = sorted((p for g in group for p in X.net_pins[g]), key=natural)
        names = ' / '.join(sorted(X.label[g] for g in group))
        users = ', '.join(X.show(p) for p in (od or ps)[:6])
        conns = [p for p in gp if X.etype.get(p.split('.')[0]) == 'connector']
        if conns:
            F.add('open_drain_pullup_offboard', 'info',
                  f"Open-drain/I2C signal {names} ({users}) has no pull-up on this board; it leaves through "
                  f"{', '.join(conns)}. Confirm the pull-up is on the mating board.",
                  f'net={lab}', dict(nets=sorted(X.label[g] for g in group), pins=gp), net=lab)
        else:
            F.add('open_drain_no_pullup', 'warning',
                  f"Open-drain/I2C signal {names} ({users}) has no pull-up to a rail anywhere on its traced path.",
                  f'net={lab}', dict(nets=sorted(X.label[g] for g in group), pins=gp), net=lab)

    # reset/enable inputs whose only driver is a connector
    ext_seen = set()
    for key, a in sorted(X.pin_attr.items(), key=lambda kv: natural(kv[0])):
        r = key.split('.', 1)[0]
        if r in X.dnp or X.etype.get(r) != 'ic' or not CONTROL_PIN.match(X.pname(key)):
            continue
        if a.get('electrical') in ('Output', 'Power', 'OpenCollector', 'OpenEmitter'):
            continue
        n = a['target']
        if X.cls(n) in ('power', 'ground'):
            continue
        group, pulled = X.trace(n)
        if pulled:
            continue
        others = [p for g in group for p in X.net_pins[g] if p != key and p.split('.')[0] not in X.dnp]
        other_types = {X.etype.get(p.split('.')[0]) for p in others}
        if not others or other_types - {'connector', 'testpoint', 'resistor', 'inductor', 'ferrite', 'capacitor', 'diode'}:
            continue                                    # floating altogether (single_pin_net) or driven on board
        conns = sorted(p for p in others if X.etype.get(p.split('.')[0]) == 'connector')
        if conns:
            subj = f'ref={r}' if r not in ext_seen else f'ref={r};pin={a["pin"]}'   # ref alone, as earlier builds keyed it
            ext_seen.add(r)
            F.add('control_pin_only_external', 'info',
                  f"{X.show(key)} is driven only through {', '.join(conns)}: with nothing plugged in it floats "
                  f"(no pull-up or pull-down on this board; check the datasheet for an internal one).", subj,
                  dict(nets=sorted(X.label[g] for g in group), pins=sorted(others + [key])), ref=r)

    # digital differential pairs with legs swapped
    labels = {X.label[n]: n for n in X.net_pins}
    for lab, n in labels.items():
        m = re.match(r'^(.*?)(D\+|DP|_P|\+)$', lab, re.I)
        if not m:
            continue
        stem = m.group(1)
        neg = {'D+': 'D-', 'DP': 'DM', '_P': '_N', '+': '-'}[m.group(2).upper()]
        mate = next((l for l in (stem + neg, stem + neg.lower()) if l in labels), None)
        if not mate:
            continue
        for leg, other, want, bad in ((lab, mate, PIN_POS, PIN_NEG), (mate, lab, PIN_NEG, PIN_POS)):
            for p in X.net_pins[labels[leg]]:
                r = p.split('.', 1)[0]
                if X.etype.get(r) not in ('ic', 'connector') or r in X.dnp:
                    continue
                if bad.match(X.pname(p)) and not want.match(X.pname(p)):
                    F.add('diff_pair_polarity', 'warning',
                          f"Pair {lab}/{mate}: {X.show(p)} is a {'negative' if bad is PIN_NEG else 'positive'} pin on the "
                          f"{'positive' if leg == lab else 'negative'} leg ({leg}). P and N may be swapped.",
                          f'net={leg};ref={r}', dict(nets=[lab, mate], pins=[p]), net=leg, ref=r)


def power(F, X):
    for n, ps in X.net_pins.items():
        if X.cls(n):
            continue
        pw = [p for p in ps if (X.pin_attr.get(p) or {}).get('electrical') == 'Power' and p.split('.')[0] not in X.dnp]
        if pw:
            lab = X.label[n]
            F.add('power_pin_on_unclassified_net', 'info',
                  f"Net '{lab}' carries power pin(s) ({', '.join(X.show(p) for p in pw[:6])}) but its name is not a rail "
                  f"name: an unnamed or internally regulated rail. Check it is meant to be.", f'net={lab}',
                  dict(nets=[lab], pins=pw), net=lab)

    # capacitor voltage rating vs the rails across it
    for r, c in sorted(X.comps.items(), key=lambda kv: natural(kv[0])):
        if c['element_type'] != 'capacitor' or r in X.dnp or len(X.pins_by_ref.get(r, ())) != 2:
            continue
        desc = c.get('description') or ''
        if VOLT_RANGE.search(desc):
            continue
        vs = {float(v) * (1000 if k else 1) for v, k in VOLT.findall(desc)}
        if len(vs) != 1:
            continue
        rated = vs.pop()
        (_, a), (_, b) = X.pins_by_ref[r]
        va, vb = X.volt(a), X.volt(b)
        if va is None or vb is None:
            continue
        across = abs(va - vb)
        if across == 0 or rated <= 0:
            continue
        pn = c.get('part_number') or ''
        kind = 'tantalum' if TANTALUM.search(desc) or TANTALUM.search(pn) else \
            'electrolytic' if ELECTROLYTIC.search(desc) else 'ceramic' if DIELECTRIC.search(desc) or 'CER' in desc.upper() else 'capacitor'
        frac = across / rated
        sev = None
        if frac > 1:
            sev, why = 'error', 'above its rating'
        elif kind == 'tantalum' and frac > 0.5:
            sev, why = 'warning', 'above 50 % of its rating (tantalum derating)'
        elif kind == 'electrolytic' and frac > 0.8:
            sev, why = 'warning', 'above 80 % of its rating'
        elif kind == 'ceramic' and frac > 0.8:
            sev, why = 'info', 'above 80 % of its rating (ceramic capacitance drops with DC bias)'
        if sev:
            la, lb = X.label[a], X.label[b]
            F.add('cap_rating_below_rail', sev,
                  f"{r} ({pn or c.get('value')}, {kind}) is rated {rated:g} V with {across:g} V across it ({la}, {lb}): {why}.",
                  f'ref={r}', dict(refs=[r], rated_v=rated, across_v=across, nets=[la, lb]), ref=r, mpn=pn or None)

    # diodes and LEDs whose pins carry no anode/cathode names
    unk = collections.defaultdict(list)
    for r, c in X.comps.items():
        if c['element_type'] not in ('diode', 'led') or r in X.dnp:
            continue
        ps = [f'{r}.{p}' for p, _ in X.pins_by_ref.get(r, ())]
        if len(ps) == 2 and all(X.pin_attr[p].get('polarity') in (None, 'unknown') for p in ps):
            unk[c.get('part_number') or c.get('lib_ref') or r].append(r)
    for pn, refs in sorted(unk.items()):
        refs = sorted(refs, key=natural)
        F.add('diode_polarity_unknown', 'info',
              f"{pn}: {len(refs)} part(s) ({', '.join(refs[:8])}{'…' if len(refs) > 8 else ''}) have numbered pins with no "
              f"anode/cathode names, so orientation cannot be checked from the schematic. Check pin 1 against the datasheet.",
              f'mpn={pn}', dict(refs=refs), mpn=pn)

    # protection parts with no path to ground or a rail
    for r, c in sorted(X.comps.items(), key=lambda kv: natural(kv[0])):
        if r in X.dnp or c['element_type'] not in ('diode', 'ic', 'other'):
            continue
        text = ' '.join(filter(None, (c.get('description'), c.get('comment'))))
        if not (PROTECTION.search(text) or PROTECTION_PN.match(c.get('part_number') or '')):
            continue
        nets = {n for _, n in X.pins_by_ref.get(r, ())}
        if not nets or any(X.cls(n) in ('power', 'ground') for n in nets):
            continue
        if len(nets) < 2:
            continue
        F.add('protection_not_referenced', 'error',
              f"{r} ({c.get('part_number')}) is a protection part but connects only to signal nets "
              f"({', '.join(sorted(X.label[n] for n in nets))}); with no path to ground or a rail it cannot clamp.",
              f'ref={r}', dict(refs=[r], nets=sorted(X.label[n] for n in nets)), ref=r, mpn=c.get('part_number'))


def bom_text(F, X):
    lines = collections.defaultdict(list)
    for r, c in X.comps.items():
        if c.get('bom_line') is not None and c.get('description'):
            lines[c['bom_line']].append(r)
    for line, refs in sorted(lines.items(), key=lambda kv: kv[0]):
        refs = sorted(refs, key=natural)
        c = X.comps[refs[0]]
        desc = c['description']
        if c['element_type'] == 'capacitor' and not VOLT_RANGE.search(desc):
            vs = sorted({float(v) * (1000 if k else 1) for v, k in VOLT.findall(desc)})
            if len(vs) > 1:
                F.add('bom_description_conflict', 'warning',
                      f"BOM line {line} ({c.get('part_number')}; {len(refs)} refs) description gives more than one voltage "
                      f"rating: {', '.join(f'{v:g} V' for v in vs)}.", f'bom_line={line};kind=voltage',
                      dict(refs=refs, description=desc), bom_line=line, mpn=c.get('part_number'))
        ds = sorted({d.upper().replace('NP0', 'C0G') for d in DIELECTRIC.findall(desc)})
        if len(ds) > 1:
            F.add('bom_description_conflict', 'warning',
                  f"BOM line {line} ({c.get('part_number')}; {len(refs)} refs) description names more than one dielectric: "
                  f"{', '.join(ds)}.", f'bom_line={line};kind=dielectric',
                  dict(refs=refs, description=desc), bom_line=line, mpn=c.get('part_number'))


# ---------------------------------------------------------------------------------------- one build
def promote(X, cross):
    out = []
    for x in cross:
        rule = x['rule']
        f = {k: v for k, v in x.items() if k not in ('inputs',)}
        sev = CROSS_SEVERITY.get(rule, x.get('severity', 'warning'))
        if rule == 'bom_part_number_differs':
            m = re.search(r"says (.+?), the schematic part says (.+?)\.$", x.get('detail') or '')
            if m and m.group(1).strip() == m.group(2).strip().lstrip("'"):
                continue                                # an Excel text mark ' read by an older build, not a difference
        if rule == 'bom_designator_not_in_schematic' and re.match(r'^PCBA?\d*$', x.get('ref') or ''):
            sev = 'info'                                # the bare board is a BOM line with no symbol
        if rule == 'bom_omission':
            r = x.get('ref')
            c = X.comps.get(r) or {}
            if re.search(r'part kind: [^)]*no BOM', x.get('detail') or '', re.I):
                if c.get('element_type') in MECHANICAL | {'other', None}:
                    sev = 'info'
                else:
                    f['detail'] = (x['detail'].rstrip('.') + '. The schematic part kind keeps it off the BOM on purpose, '
                                   'but it is a fitted electrical part: confirm with the designer that it is assembled.')
        f['severity'] = sev
        f['source'] = 'cross_check'
        out.append(f)
    return out


# ----------------------------------------------------------------------------------------- layout
def layout_files(bundle, board):
    """(PcbDoc, DRC report) for a board from job.json, or (None, None). Paths are relative to the bundle."""
    try:
        job = json.loads((Path(bundle) / 'job.json').read_text(encoding='utf-8'))
    except (OSError, ValueError):
        return None, None
    B = (job.get('boards') or {}).get(board) or {}
    def given(k):
        return Path(bundle) / B[k] if B.get(k) and (Path(bundle) / B[k]).is_file() else None
    pcb, drc = given('pcbdoc'), given('drc')
    proj = given('project')
    if proj and not pcb:
        docs = sorted(proj.parent.glob('*.PcbDoc')) or sorted(proj.parent.glob('*.pcbdoc'))
        pcb = docs[0] if len(docs) == 1 else None
    if proj and not drc:
        found = [p for p in proj.parent.rglob('Design Rule Check*') if p.suffix.lower() in ('.drc', '.html', '.htm')
                 and not any(part in SKIP_DIRS or part in ('History', '__Previews') for part in p.parts)]
        found.sort(key=lambda p: (p.suffix.lower() != '.drc', -p.stat().st_mtime))
        drc = found[0] if found else None
    return pcb, drc


def layout(F, X, pcb_path, drc_path):
    """Compare the graph with the PcbDoc's pads, and judge the DRC report's short circuits. Returns the
    graph pins (ref, pin) whose net the layout reads differently, and the nets they are on in the graph."""
    import altium_pcb
    try:
        pcb = altium_pcb.read_pcbdoc(str(pcb_path))
    except Exception as e:                                       # a layout this reader cannot follow
        F.add('pcb_layout_net_differs', 'info', f'{pcb_path.name}: not compared ({e}).', f'detail=unreadable')
        return set(), set()
    gnet = {}
    for p in X.g['pins']:
        gnet[(ref_of(p['source']), p['pin'])] = p['target']
    pnet = {pin: n for n, pins in altium_pcb.pcb_nets(pcb).items() for pin in pins}
    common = [k for k in gnet if k in pnet]
    by_pcb, by_graph = collections.defaultdict(set), collections.defaultdict(set)
    for k in common:
        by_pcb[pnet[k]].add(gnet[k]); by_graph[gnet[k]].add(pnet[k])
    odd_pins, odd_nets = set(), set()
    def label(nid):
        return (X.nets.get(nid) or {}).get('label') or nid.split('::', 1)[-1]
    for pn, gs in sorted(by_pcb.items()):
        if len(gs) < 2:
            continue
        main = max(gs, key=lambda n: (label(n) == pn, sum(1 for k in common if gnet[k] == n), n))
        minor = sorted(gs - {main})                     # the main one: the same name as the layout's, else the largest
        pins = sorted((f'{r}.{p}' for (r, p) in common if pnet[(r, p)] == pn and gnet[(r, p)] in minor), key=natural)
        odd_pins |= {(r, p) for (r, p) in common if pnet[(r, p)] == pn and gnet[(r, p)] in minor}; odd_nets |= set(minor)
        F.add('pcb_layout_net_differs', 'warning',
              f"The layout ({pcb_path.name}) has one net {pn} where the schematic reading has "
              f"{len(gs)}: {', '.join(sorted(label(n) for n in gs))}. Pins read apart: {', '.join(pins[:10])}. "
              f"Usually a reader limit (net label vs power port, scope); findings on these pins are suspect.",
              f'net={pn}', dict(pcb_net=pn, graph_nets=sorted(label(n) for n in gs), pins=pins), net=pn)
    for gn, ps in sorted(by_graph.items()):
        if len(ps) < 2:
            continue
        pins = sorted((f'{r}.{p}' for (r, p) in common if gnet[(r, p)] == gn), key=natural)
        odd_nets.add(gn)
        F.add('pcb_layout_net_differs', 'warning',
              f"Schematic net {label(gn)} is {len(ps)} nets in the layout ({pcb_path.name}): {', '.join(sorted(ps))}. "
              f"Pins: {', '.join(pins[:10])}. Either the layout is out of date or the schematic reading joined them wrongly.",
              f'net={label(gn)};split', dict(graph_net=label(gn), pcb_nets=sorted(ps), pins=pins), net=label(gn))
    if drc_path:
        for s in altium_pcb.drc_shorts(str(drc_path), pcb):
            sev = {'short': 'error', 'unknown': 'warning'}.get(s['verdict'], 'info')
            nets = ', '.join(f'{ly}: {"/".join(n) or "none"}' for ly, n in sorted((s.get('pour_nets') or {}).items()))
            F.add('drc_short_circuit', sev,
                  f"{drc_path.name}: {s['violations']} short-circuit violation(s) on {s['subject']}"
                  f"{' (pour nets ' + nets + ')' if nets else ''}. "
                  + {'short': 'A real short: ', 'no_short': 'Not a short: ', 'unknown': 'Not settled: '}[s['verdict']] + s['why'] + '.',
                  f"pad={s['subject']}", dict(verdict=s['verdict'], pad=s.get('pad'), pour_nets=s.get('pour_nets'),
                                              violations=s['violations']),
                  ref=(s.get('pad') or {}).get('ref'))
    return odd_pins, odd_nets


def check(g, waivers, layout_paths=(None, None)):
    X = Ctx(g)
    F = Findings()
    connectivity(F, X)
    signals(F, X)
    power(F, X)
    bom_text(F, X)
    graph_found = list(F.items)
    if layout_paths[0]:
        odd_pins, odd_nets = layout(F, X, *layout_paths)
        odd_refs = {r for r, _ in odd_pins}
        labels = {(X.nets.get(n) or {}).get('label') or n.split('::', 1)[-1] for n in odd_nets}
        for f in graph_found:
            if (f.get('ref') and f['ref'] in odd_refs) or (f.get('net') and f['net'] in labels) or \
                    any(n in (f.get('detail') or '') for n in labels if '#' in n):
                f['layout_conflict'] = True
                f['detail'] += ' The layout reads this part or net differently (see pcb_layout_net_differs): ' \
                               'confirm in the layout before reporting.'
        for f in F.items:
            if f['rule'] in LAYOUT_RULES:
                f['source'] = 'layout'
    items = promote(X, (g.get('cross_checks') or {}).get('items') or [])
    items += F.items
    computed = GRAPH_RULES | {i['rule'] for i in items}
    for f in (g.get('erc') or {}).get('findings') or []:   # a build from before this rule set
        if f['rule'] not in computed and f['rule'] not in CAT:
            f = dict(f, source='build')
            if not f.get('subject_key') and bgcore.subject_key(f):
                f['subject_key'] = bgcore.subject_key(f)
            items.append(f)
        elif f['rule'] in CAT and f['rule'] not in GRAPH_RULES and not (g.get('cross_checks') or {}).get('items'):
            items.append(dict(f, source='build'))          # old build: its BOM/netlist checks have no cross_checks
    for f in items:
        cat, basis = CAT.get(f['rule'], ('Datasheet (earlier build)', 'earlier build'))
        f.setdefault('category', cat); f.setdefault('basis', basis)
    bgcore.apply_waivers(items, waivers, derive_key=False)
    items.sort(key=lambda f: (SEV_ORDER.index(f['severity']) if f['severity'] in SEV_ORDER else 9, f['category'],
                              f['rule'], natural(f.get('subject_key') or '')))
    return items, F.inputs


def latest(builds):
    return bgcore.latest(builds, domain='pcb')


def plugin_version():
    p = Path(__file__).resolve().parents[3] / '.claude-plugin' / 'plugin.json'
    try:
        return json.loads(p.read_text(encoding='utf-8'))['version']
    except Exception:
        return None


def run_bundle(bundle, created_at=None):
    bg = Path(bundle) / 'board-graph'
    builds = bgcore.load_builds(bundle)
    waivers = bgcore.read_waivers(bundle)
    boards = []
    for b in latest(builds):
        g = b['graph']
        items, inputs = check(g, waivers, layout_files(bundle, g['board']))
        open_ = [f for f in items if not f['waived']]
        boards.append(dict(
            board=g['board'], build_id=b['build_id'], build_no=b['build_no'], completeness=g.get('completeness'),
            count=len(items),
            by_severity={s: sum(1 for f in open_ if f['severity'] == s) for s in SEV_ORDER},
            waived=len(items) - len(open_), findings=items, finding_inputs=inputs))
    if not boards:
        return None
    doc = dict(schema=SCHEMA, ruleset=RULESET, plugin_version=plugin_version(),
               created_at=created_at or datetime.now(timezone.utc).isoformat(timespec='seconds'),
               note='Design findings of the latest build of each board. Computed from builds.json, which is not changed. '
                    'by_severity counts open (not waived) findings.',
               not_computed='Datasheet rules (supply limits, control pins, required pins, setting resistors, pin names) '
                            'and the reviewer pass.',
               boards=boards)
    (bg / 'findings.json').write_text(json.dumps(doc, indent=1, ensure_ascii=False), encoding='utf-8')
    with (bg / 'design_checks.csv').open('w', newline='', encoding='utf-8') as fh:
        w = csv.writer(fh)
        w.writerow(ROW)
        for bd in boards:
            for f in bd['findings']:
                w.writerow(row(bd['board'], f))
    return doc


ROW = ['board', 'severity', 'category', 'rule', 'subject', 'finding', 'source', 'status', 'waiver_id', 'subject_key']


def row(board, f):
    subj = f.get('ref') or f.get('net') or f.get('lib_ref') or f.get('mpn') or \
        (f"BOM line {f['bom_line']}" if f.get('bom_line') is not None else '')
    return [board, f['severity'], f['category'], f['rule'], subj, f.get('detail', ''), f.get('source', ''),
            f['status'], f.get('waiver_id') or '', f.get('subject_key') or '']


def bundles_in(root, depth=3):
    return bgcore.find_bundles(root, depth)


def main(argv):
    rollup, quiet, roots = None, False, []
    it = iter(argv)
    for a in it:
        if a == '--rollup':
            rollup = next(it)
        elif a == '--quiet':
            quiet = True
        else:
            roots.append(a)
    if not roots:
        sys.exit(__doc__)
    rows = []
    for r in roots:
        for b in bundles_in(r):
            try:
                doc = run_bundle(b)
            except (ValueError, KeyError) as e:
                print(f'{b.name}: skipped, builds.json not readable ({e})')
                continue
            if not doc:
                if not quiet:
                    print(f'{b.name}: no PCB build, skipped')
                continue
            for bd in doc['boards']:
                s = bd['by_severity']
                print(f"{bd['board']}: build {bd['build_no']} ({bd['completeness']}), {bd['count']} findings; open "
                      f"{s['error']} error, {s['warning']} warning, {s['info']} info; {bd['waived']} waived")
                rows += [row(bd['board'], f) for f in bd['findings']]
    if rollup:
        with open(rollup, 'w', newline='', encoding='utf-8') as fh:
            w = csv.writer(fh)
            w.writerow(ROW)
            w.writerows(rows)
        print(f'rollup: {rollup} ({len(rows)} findings)')


if __name__ == '__main__':
    main(sys.argv[1:])
