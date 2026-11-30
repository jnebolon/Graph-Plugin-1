"""Design-rule checks on a panel-graph. Produces out/<panel>_drc.json"""
import json, re, sys, os, collections
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import cfg

# ---- reference data -------------------------------------------------------------------
# Max overcurrent protection per conductor (UL 508A Table 28.1 power; control-circuit 18/16 AWG per UL 508A 43 / NFPA 79 Table 14.4)
MAX_OCPD = {'20': 5, '18': 7, '16': 10, '14': 15, '12': 20, '10': 30, '8': 40, '6': 55}
# NEC 250.122 minimum equipment grounding conductor for an OCPD rating
EGC = [(15, '14'), (20, '12'), (60, '10'), (100, '8')]
# terminal / device conductor ranges come from parts.json (awg_range [smallest, largest], line_awg_range,
# max_conductors) and from job.json terminal_notes (ranges printed on the drawing).
TERM_RANGE = {pn: tuple(p['awg_range']) for pn, p in cfg.PARTS.items() if p.get('kind') == 'terminal' and p.get('awg_range')}
TERM_LINE = {pn: tuple(p['line_awg_range']) for pn, p in cfg.PARTS.items() if p.get('line_awg_range')}
DRAWING_NOTE_RANGE = {n['tag']: (n['awg'][0], n['awg'][1], n['note'], tuple(n['pins'])) for n in cfg.J.get('terminal_notes', [])}
DEVICE_RANGE = {pn: (p['awg_range'][0], p['awg_range'][1], p['max_conductors'], p.get('doc', pn)) for pn, p in cfg.PARTS.items()
                if p.get('kind') != 'terminal' and p.get('max_conductors') and p.get('awg_range')}


def awg(g):
    try: return int(g)
    except: return None

def bare(p):  # 'UV-100[WARNING]:p1' -> ('UV-100','WARNING','p1')
    m = re.match(r'^(.*?)(?:\[(.*?)\])?:(.*)$', p)
    return (m.group(1), m.group(2), m.group(3)) if m else (p, None, None)

CONTACT_GROUPS = [{'11', '12', '14'}, {'21', '22', '24'}, {'31', '32', '34'}, {'13', '14'}, {'23', '24'}, {'33', '34'},
                  {'COM', 'NO', 'NC'}, {'21', '22'}, {'31', '32'}, {'3', '4'}]

CTX = {}
def run(panel, extra=None):
    if cfg.missing_roles():
        sys.exit(f'job.json is missing role tags the checks need: {", ".join(cfg.missing_roles())} (under "nets"). Run the graph stage and confirm the roles first.')
    g = cfg.load(f'{panel}_graph.json')
    pages = cfg.load(f'{panel}_pages.json')
    drawn = cfg.load(f'{panel}_cb_ratings.json')
    D = g['devices']; nets = {n['id']: n for n in g['nets']}
    pin_nets = collections.defaultdict(set)
    for n in g['nets']:
        for p in n['pins']:
            d, f, pn = bare(p); pin_nets[(d, pn)].add(n['id'])
    for t, d in D.items():
        for pn, al in (d.get('pin_aliases') or {}).items():
            for a in al:
                for nid in pin_nets.get((t, pn), ()): pin_nets[(t, a)].add(nid)
    def nets_of(dev, pin): return pin_nets.get((dev, pin), set())
    findings = []
    def add(sev, rule, msg, **kw): findings.append(dict(severity=sev, rule=rule, message=msg, **kw))

    # ---------- breaker ratings: BOM part number vs value drawn ----------------------------
    rating = {}
    for t, d in D.items():
        if d['category'] != 'circuit_breaker': continue
        pn = (d.get('pn') or [''])[0]
        P_ = cfg.part(pn)
        adj = bool(P_.get('adjustable'))
        bom_a = None if adj else P_.get('rating_a')
        dr = drawn.get(t)
        rating[t] = dr if dr is not None else bom_a
        if bom_a is not None and dr is not None and abs(bom_a - dr) > 0.01:
            add('error', 'breaker_rating_mismatch', f'{t}: drawing shows {dr:g} A but BOM part {pn} is {bom_a:g} A.', device=t)
        if adj:
            lo_, hi_ = P_['adjustable']
            rating[t] = dr if dr is not None else P_.get('rating_a', hi_)
            if dr is not None and not (lo_ <= dr <= hi_):
                add('error', 'breaker_rating_mismatch', f'{t}: drawn {dr:g} A is outside the {lo_:g}-{hi_:g} A range of {pn}.', device=t)
        if rating[t] is None:
            add('review', 'breaker_rating_unknown', f'{t} ({pn or "no part number"}): no rating drawn and none in parts.json; protection checks skip it.', device=t)
            del rating[t]
    # fuses inside X12 fuse terminals (0.25 A drawn); treat as OCPD on the U2 side
    fuse_amp = cfg.NETS.get('fuse_terminal_a', 0.25)
    RET_BARS = cfg.PE_BARS | cfg.DC_COMMONS | cfg.AC_NEUTRAL

    # ---------- return nets (never traverse into these) --------------------------------------
    def is_return(n):
        for p in n['pins']:
            d_, f_, pin = bare(p)
            if d_ in RET_BARS: return True
            if D.get(d_, {}).get('category') == 'power_supply' and pin in ('-', 'N/-', 'G'): return True
            if re.fullmatch(r'\d*DC-J?', pin or '') or re.search(r'GND$', pin or ''): return True
            if d_ == cfg.SUPPLY and pin in ('N', 'G', 'PE'): return True
        return False
    returns = {n['id'] for n in g['nets'] if is_return(n)}
    # ---------- pass-through elements --------------------------------------------------------
    def pairs_for(t, d, include_breakers):
        pins = set(d['pins']) | {a for al in (d.get('pin_aliases') or {}).values() for a in al}
        grps = []
        if d['category'] in ('relay', 'pushbutton', 'disconnect', 'power_supply', 'surge_protector'):
            grps += [g_ & pins for g_ in CONTACT_GROUPS if len(g_ & pins) >= 2]
        if d['category'] == 'disconnect':
            grps += [{'1', '2'}, {'3', '4'}, {'5', '6'}, {'7', '8'}]
        if include_breakers and d['category'] == 'circuit_breaker':
            grps += [{'1', '2'}, {'1.1', '2.1'}, {'1.1', '2.2'}, {'1.2', '2.1'}]
        if d['category'] == 'terminal_strip':
            for p in d['pins']:
                m = re.fullmatch(r'(\d+)U1', p)
                if m: grps.append({p, f'{m.group(1)}U2'})
        return grps
    def build_passes(include_breakers):
        ps = collections.defaultdict(set)
        for t, d in D.items():
            for grp in pairs_for(t, d, include_breakers):
                ns = set()
                for pn in grp: ns |= nets_of(t, pn)
                for a in ns:
                    for b in ns:
                        if a != b: ps[a].add((b, t))
        return ps
    passes = build_passes(False)
    dom_passes = build_passes(True)
    def bfs(starts, ps):
        seen = set(); stack = list(starts)
        while stack:
            n = stack.pop()
            if n in seen or n in returns: continue
            seen.add(n)
            for b, _ in ps.get(n, ()): stack.append(b)
        return seen
    ac_dom = bfs(set().union(*[nets_of(cfg.DISCONNECT, p_) for p_ in cfg.DIS_LOAD_PINS]), dom_passes)
    dc_dom = bfs(set().union(*[nets_of(t, '+') for t, d in D.items() if d['category'] == 'power_supply']), dom_passes)
    # ---------- propagate protection from each breaker output through contacts & fuses -------
    out_pins = []
    for t in rating:
        for pn in ('2', '2.1', '2.2'):
            for nid in nets_of(t, pn): out_pins.append((t, nid))
    prot = collections.defaultdict(dict); via = collections.defaultdict(dict)
    for brk, nid in out_pins:
        stack = [(nid, rating[brk], brk)]; seen = set()
        while stack:
            n, rr, path = stack.pop()
            if n in seen or n in returns: continue
            seen.add(n)
            if rr > prot[n].get(brk, -1): prot[n][brk] = rr; via[n][brk] = path
            for b, how in passes.get(n, ()):
                r2 = min(rr, fuse_amp) if D.get(how, {}).get('category') == 'terminal_strip' else rr
                stack.append((b, r2, path + ' > ' + how))

    # ---------- wire gauge vs protection ---------------------------------------------------
    gauge_rows = []
    for w in g['wires']:
        a = awg(w['gauge']); n = w['net']
        if a is None: continue
        p = prot.get(n)
        if not p:
            continue
        worst = max(p.values()); brk = max(p, key=p.get)
        lim = MAX_OCPD.get(str(a))
        ok = lim is not None and worst <= lim
        gauge_rows.append(dict(wire=w['number'], awg=a, net=n, ocpd=worst, by=brk, ok=ok))
        if lim is None: continue
        if not ok:
            sev = 'error' if a >= 18 or worst > lim * 1.5 else 'warning'
            if a == 20:
                add('warning', 'gauge_vs_ocpd', f'Wire {w["number"]} is AWG 20 on a net protected at {worst:g} A by {brk} ({via[n][brk]}). AWG 20 is only acceptable in a limited-energy / Class 2 circuit; otherwise UL 508A expects AWG 18 minimum and ≤5 A on AWG 20.', wire=w['number'], net=n)
            else:
                add(sev, 'gauge_vs_ocpd', f'Wire {w["number"]} (AWG {a}) is on a net protected at {worst:g} A by {brk}; AWG {a} should be protected at ≤{lim} A.', wire=w['number'], net=n)
    # unprotected line-side taps (conductors upstream of the first breaker)
    for w in g['wires']:
        ends = [e for e in w['ends'] if e['kind'] != 'junction']
        if any(e.get('device') == cfg.DISCONNECT for e in ends) and w['net'] not in prot and w['color'] != 'White' and w['net'] not in returns:
            add('review', 'line_side_tap', f'Wire {w["number"]} (AWG {w["gauge"]}, {w["color"]}) runs from {cfg.DISCONNECT} to ' + ', '.join(f"{e.get('device')}:{e.get('pin')}" for e in ends if e.get('device') != cfg.DISCONNECT) + f' and is protected only by the customer feeder breaker' + (f' (panel FLA {cfg.J["panel_fla"]} A)' if cfg.J.get('panel_fla') else '') + '. Confirm the feeder OCPD and the UL 508A feeder-tap rule.', wire=w['number'])
    # ---------- terminal conductor range ---------------------------------------------------
    pn_of_strip = {}
    for t, d in D.items():
        if d['category'] == 'terminal_strip':
            pn_of_strip[t] = [p for p in d.get('pn', []) if p in TERM_RANGE]
    for w in g['wires']:
        a = awg(w['gauge'])
        if a is None: continue
        for e in w['ends']:
            t = e.get('device'); pin = e.get('pin') or ''
            if t in DRAWING_NOTE_RANGE and pin in DRAWING_NOTE_RANGE[t][3]:
                lo, hi, why, _ = DRAWING_NOTE_RANGE[t]
                if not (hi <= a <= lo):
                    add('error', 'terminal_wire_range', f'Wire {w["number"]} is AWG {a} but lands on {t}:{pin}; {why}.', wire=w['number'], device=t)
            pns = pn_of_strip.get(t)
            if not pns:
                dd = D.get(t, {})
                pns = [p for p in dd.get('pn', []) if p in TERM_RANGE]
                if not pns: continue
            if len(pns) > 1:
                pns = [p for p in pns if (('DC' in pin) == bool(cfg.PARTS[p].get('dc_feed')))] or pns
            ranges = [TERM_LINE.get(p) if (D.get(t, {}).get('category') == 'distribution_block' and pin in ('a',)) else TERM_RANGE[p] for p in pns]
            if all(not (hi <= a <= lo) for lo, hi in ranges if lo):
                add('error', 'terminal_wire_range', f'Wire {w["number"]} (AWG {a}) lands on {t}:{pin}, part {"/".join(pns)} accepts AWG {ranges[0][0]}-{ranges[0][1]}.', wire=w['number'], device=t)
    # ---------- conductors per terminal point ---------------------------------------------
    cnt = collections.Counter()
    for w in g['wires']:
        for e in w['ends']:
            if e['kind'] in ('terminal', 'device') and e.get('device') and e.get('pin') and not e.get('pin_synthetic'):
                cnt[(e['device'], e['pin'])] += 1
    for (t, p), c in cnt.items():
        pns_ = (D.get(t, {}).get('pn') or [])
        dr_ = next((DEVICE_RANGE[p_] for p_ in pns_ if p_ in DEVICE_RANGE), None)
        if dr_ and c > dr_[2]:
            add('error', 'conductors_per_point', f'{c} wires land on {t}:{p}, but {dr_[3]}. Use a power distribution block or a two-conductor lug listed for the terminal.', device=t)
            continue
        allowed = max([cfg.part(p_).get('clamp_points', 2) for p_ in pns_] or [2])
        if c > allowed:
            add('review', 'conductors_per_point', f'{c} wires land on {t}:{p} but {"/".join(pns_) or "the part"} has {allowed} clamping points. Use a jumper, twin ferrule or another terminal.', device=t)
        elif c == 2 and D.get(t, {}).get('category') == 'terminal_strip' and not re.search(r'GND', p):
            pass
    # ---------- EGC sizing --------------------------------------------------------------------
    pe_nets = {n['id'] for n in g['nets'] if any(bare(p)[0] in cfg.PE_BARS for p in n['pins']) or any(re.search(r'GND|PE', bare(p)[2] or '') and bare(p)[0].startswith('X') for p in n['pins'])}
    # field device L/GND pairs
    for t, d in D.items():
        if d['category'] != 'field_device': continue
        lw = [w for w in g['wires'] if any(e.get('device') == t and e.get('pin') in ('L', '1') for e in w['ends']) and w['color'] == 'Black']
        gw = [w for w in g['wires'] if any(e.get('device') == t and e.get('pin') in ('GND', 'PE') for e in w['ends'])]
        if lw and gw:
            r = max(prot.get(lw[0]['net'], {0: 0}).values())
            need = next(s for lim, s in EGC if r <= lim)
            if awg(gw[0]['gauge']) and awg(gw[0]['gauge']) > int(need):
                add('error', 'egc_size', f'{t}: ground wire {gw[0]["number"]} is AWG {gw[0]["gauge"]} but its supply is protected at {r:g} A; NEC 250.122 needs AWG {need}.', device=t)
    # ---------- conductor colour vs role --------------------------------------------------------
    def role(n):
        devs = {bare(p)[0] for p in n['pins']}; pins = n['pins']
        if devs & cfg.DC_COMMONS: return 'DC 0V'
        if n['id'] in pe_nets: return 'PE'
        if any(d_.startswith('SH') for d_ in devs): return 'shield'
        if devs & cfg.AC_NEUTRAL or any(bare(p)[2] in ('N', 'N/-') and D.get(bare(p)[0], {}).get('category') in ('power_supply', 'surge_protector', 'enclosure_ac') for p in pins): return 'AC neutral'
        if any(re.fullmatch(r'\d+DC-', bare(p)[2] or '') for p in pins): return 'DC 0V'
        if n['id'] in ac_dom: return 'AC line'
        if n['id'] in dc_dom: return 'DC +24V'
        return None
    EXPECT = {k: set(v) for k, v in cfg.COLOURS.items()}
    PE_COL = EXPECT.get('PE', {'Green-Yellow'})
    roles = {n['id']: role(n) for n in g['nets']}
    for w in g['wires']:
        r = roles.get(w['net'])
        if w['color'] in PE_COL and r not in ('PE', 'shield'):
            add('error', 'colour_vs_role', f'Wire {w["number"]} is Green-Yellow but its net is {r or "a signal net"} ({nets[w["net"]]["name"]}). Green-Yellow is reserved for protective earth.', wire=w['number'])
        if w['field'] or r is None: continue
        if r in EXPECT and w['color'] not in EXPECT[r]:
            add('warning', 'colour_vs_role', f'Wire {w["number"]} is {w["color"]} on a {r} net ({nets[w["net"]]["name"]}); the rest of the panel uses {"/".join(EXPECT[r])} for {r}.', wire=w['number'])
    # ---------- 0 V / PE bonding ---------------------------------------------------------------
    for n in g['nets']:
        devs = {bare(p)[0] for p in n['pins']}
        if devs & cfg.DC_COMMONS and (devs & cfg.PE_BARS or any(p.startswith(cfg.SUPPLY) for p in n['pins'])):
            add('review', 'dc0v_pe_same_net', f'Net {n["name"]} is both the 24 V DC common and protective earth: it contains {", ".join(sorted(p for p in n["pins"] if bare(p)[0] in cfg.PE_BARS | {cfg.SUPPLY}))}. If that is intended (PELV), make it one deliberate bond; if not, two different circuits share a signal name.', net=n['id'])
    is_ps = lambda t_: D.get(t_, {}).get('category') == 'power_supply'
    bonds = [w for w in g['wires'] if any(is_ps(e.get('device')) and e.get('pin') == '-' for e in w['ends']) and any(e.get('device') in cfg.PE_BARS for e in w['ends'])]
    for w in bonds:
        ps_ = [e['device'] for e in w['ends'] if is_ps(e.get('device'))][0]
        add('info', 'dc0v_pe_bond', f'{ps_} 0 V is bonded to earth by wire {w["number"]} (AWG {w["gauge"]} {w["color"]}) to ' + ', '.join(f"{e['device']}:{e['pin']}" for e in w['ends'] if e['device'] in cfg.PE_BARS) + '.', wire=w['number'])
    if len(bonds) > 1:
        dc_nets = {nid for nid, n in nets.items() if {bare(p)[0] for p in n['pins']} & cfg.DC_COMMONS}
        tied = any(sum(1 for p in n['pins'] if is_ps(bare(p)[0]) and bare(p)[2] == '-') >= 2 and (n['id'] in dc_nets) for n in g['nets'])
        add('review', 'dc0v_pe_bond', f'0 V is bonded to earth at {len(bonds)} places (wires {", ".join(w["number"] for w in bonds)}).' + (' Both bonds land on the same earth terminal and the two 0 V systems also share a signal name, so they are effectively one 0 V system bonded twice. If the 0 V bars ({", ".join(sorted(cfg.DC_COMMONS))}) are also wired to each other, that is a loop; normally 0 V is bonded at a single point.' if tied else ' The two supplies have separate 0 V nets, so each is bonded once; fine if intended.'))
    # ---------- AC/DC mixing -----------------------------------------------------------------
    for nid in ac_dom & dc_dom:
        add('error', 'ac_dc_mixed', f'Net {nets[nid]["name"]} ({nid}) is reachable from both the 120 VAC feed and a 24 VDC supply.', net=nid)
    # ---------- PLC I/O and coils -------------------------------------------------------------
    dc0 = {nid for nid, r in roles.items() if r == 'DC 0V'}
    spare_in, spare_out = {}, {}
    for t, d in D.items():
        if d['category'] == 'relay':
            for nid in nets_of(t, 'A2'):
                if nid not in dc0:
                    add('error', 'coil_return', f'{t} coil A2 is on net {nets[nid]["name"]}, not on 0 V DC.', device=t, net=nid)
            for nid in nets_of(t, 'A1'):
                if nid not in dc_dom and not any(cfg.io_kind(bare(p)[0], D.get(bare(p)[0])) == 'DO' for p in nets[nid]['pins']):
                    add('warning', 'coil_drive', f'{t} coil A1 net {nets[nid]["name"]} has no traced 24 V source (no DO output or protected contact).', device=t)
        if d['category'] == 'plc_io_module':
            for pn in d['pins']:
                for nid in nets_of(t, pn):
                    n = nets[nid]; others = [p for p in n['pins'] if bare(p)[0] != t]
                    if re.match(r'Input \d+\+?$', pn):
                        if nid in dc_dom:
                            if any(D.get(bare(p_)[0], {}).get('category') == 'circuit_breaker' for p_ in n['pins']):
                                add('error', 'io_shorted_to_supply', f'{t} {pn} sits directly on a 24 V supply net {n["name"]}.', device=t)
                            continue
                        fdev = {bare(p_)[0] for p_ in others if D.get(bare(p_)[0], {}).get('category') == 'field_device'}
                        powered = any(nid2 in dc_dom for fd in fdev for pin2 in D[fd]['pins'] for nid2 in nets_of(fd, pin2))
                        if not fdev and all(D.get(bare(p_)[0], {}).get('category') == 'terminal_strip' for p_ in others):
                            spare_in.setdefault(t, []).append(pn)
                        elif not powered:
                            add('warning', 'io_unpowered', f'{t} {pn} (net {n["name"]}) reaches {", ".join(sorted(fdev)) or "no field device"} but no +24 V source was traced on the far side of it.', device=t, net=nid)
                    via_pass = any(D.get(bare(p2)[0], {}).get('category') == 'field_device' for b2, _ in dom_passes.get(nid, ()) for p2 in nets[b2]['pins'])
                    if re.match(r'Output \d+\+?$', pn) and not via_pass and others and all(D.get(bare(p_)[0], {}).get('category') == 'terminal_strip' for p_ in others):
                        spare_out.setdefault(t, []).append(pn)
    for t, ps_ in spare_in.items():
        add('review', 'io_terminal_only', f'{t}: {len(ps_)} inputs are wired to terminals with nothing drawn beyond them ({", ".join(ps_)}). Spare channels, or field wiring missing from the schematic.', device=t)
    for t, ps_ in spare_out.items():
        add('review', 'io_terminal_only', f'{t}: {len(ps_)} outputs go only to terminals ({", ".join(ps_)}).', device=t)
    # ---------- 0V return sizing per strip ----------------------------------------------------
    for t, d in D.items():
        if d['category'] != 'terminal_strip': continue
        plus = [w for w in g['wires'] if any(e.get('device') == t and re.fullmatch(r'\d*DC\+J?', e.get('pin') or '') for e in w['ends'])]
        minus = [w for w in g['wires'] if any(e.get('device') == t and re.fullmatch(r'\d*DC-J?', e.get('pin') or '') for e in w['ends'])]
        if plus and minus and awg(plus[0]['gauge']) and awg(minus[0]['gauge']) and awg(minus[0]['gauge']) > awg(plus[0]['gauge']):
            add('warning', 'return_smaller_than_supply', f'{t}: 0 V feed wire {minus[0]["number"]} (AWG {minus[0]["gauge"]}) is thinner than the +24 V feed {plus[0]["number"]} (AWG {plus[0]["gauge"]}).', device=t)
    # ---------- duplicate wire numbers ---------------------------------------------------------
    occ = collections.defaultdict(list)
    for r in pages:
        for w in r['wires']:
            kinds = [r['pins'].get(str(tuple(e)), {}).get('kind') for e in w['ends']]
            occ[w['number']].append((r['page'], 'offpage' in kinds))
    for num, oc in occ.items():
        complete = [p for p, off in oc if not off]
        if len(oc) > 1 and complete:
            add('error', 'duplicate_wire_number', f'Wire number {num} is used for separate wires on sheets {", ".join(str(p) for p, _ in oc)}.', wire=num)
    # ---------- PSU budget ---------------------------------------------------------------------
    for ps in [t for t, d in D.items() if d['category'] == 'power_supply']:
        pn = D[ps]['pn'][0] if D[ps].get('pn') else ''
        cap = cfg.part(pn).get('capacity_a')
        # breakers whose input sits on a net reachable from PS '+' via FAZ/comb
        start = nets_of(ps, '+'); seen = set(start); stack = list(start); feeds = set()
        while stack:
            n = stack.pop()
            for p in nets[n]['pins']:
                d_, f_, pin = bare(p)
                if D.get(d_, {}).get('category') == 'circuit_breaker' and pin.startswith('1'):
                    feeds.add(d_)
                    for n2 in nets_of(d_, '2') | nets_of(d_, '2.1'):
                        if n2 not in seen: seen.add(n2); stack.append(n2)
        ptcb = sorted(b for b in feeds if b in rating and cfg.part((D[b].get('pn') or [''])[0]).get('kind') == 'ptcb')
        tot = sum(rating[b] for b in ptcb)
        if cap and ptcb:
            add('info', 'psu_budget', f'{ps} ({pn}, {cap} A) feeds {len(ptcb)} electronic breakers totalling {tot:g} A of trip settings ({", ".join(ptcb)}). '
                + ('That exceeds the supply rating, so it relies on load diversity; the actual load needs to be summed from the device datasheets.' if tot > cap else 'Within the supply rating.'), device=ps)
    global CTX
    CTX = dict(g=g, D=D, nets=nets, nets_of=nets_of, rating=rating, returns=returns, passes=passes, dom_passes=dom_passes, ac_dom=ac_dom, dc_dom=dc_dom, prot=prot, via=via, roles=roles, out_pins=out_pins, add=add, findings=findings)
    sev_order = {'error': 0, 'warning': 1, 'review': 2, 'info': 3}
    findings.sort(key=lambda f: (sev_order[f['severity']], f['rule']))
    out = dict(panel=panel, findings=findings, ratings=rating, gauge_checks=gauge_rows,
               net_roles={k: v for k, v in roles.items() if v})
    cfg.dump(out, f'{panel}_drc.json')
    return out

if __name__ == '__main__':
    for p in sys.argv[1:] or cfg.PANELS:
        o = run(p)
        c = collections.Counter((f['severity'], f['rule']) for f in o['findings'])
        print('==', p, sorted(c.items()))
        for f in o['findings']:
            if f['severity'] != 'info' or True: print(' ', f['severity'].upper(), f['rule'], '|', f['message'])
