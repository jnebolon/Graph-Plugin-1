"""Deeper checks on the graph: control logic (E-stop coverage, restart on reset, undriven coils,
unused contacts, unwired labelled inputs, valve feedback), relay contact minimum load and coil
suppression, PE bonding, bundled ampacity, spare capacity, wire-number gaps, and a function-based
comparison between sister panels (job.json "compare").

Field-device interface checks (does the device really have a run input? is it a dry contact? what
voltage?) need a person to read the device manual; record those in findings_manual.json.
"""
import re, sys, os, json, collections
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import cfg, checks
from checks import bare

AMP75 = {'18': 14, '16': 18, '14': 20, '12': 25, '10': 35, '8': 50, '6': 65, '4': 85}   # NEC 310.16 75 °C Cu
MOTOR_RE = re.compile(cfg.J.get('motor_tag_regex', r'^(P|M|B)-'))
VALVE_RE = re.compile(cfg.J.get('valve_tag_regex', r'^XV-\d'))

def run(panel):
    checks.run(panel)
    C = checks.CTX; g = C['g']; D = C['D']; N = C['nets']; no = C['nets_of']
    F = []
    def add(sev, cat, rule, msg, **kw): F.append(dict(severity=sev, category=cat, rule=rule, message=msg, source='deep', **kw))
    pn = lambda t: (D.get(t, {}).get('pn') or [''])[0]
    P = lambda t: cfg.part(pn(t))
    io = lambda t: cfg.io_kind(t, D.get(t))
    lab = {}
    for w in g['wires']:
        for e in w['ends']:
            if e.get('channel_label'): lab[(e['device'], e['pin'])] = e['channel_label']
    def far(t, pin):
        """pins reached from t:pin through terminal strips only"""
        seen, st, out = set(), list(no(t, pin)), set()
        while st:
            n = st.pop()
            if n in seen: continue
            seen.add(n)
            for x in N[n]['pins']:
                d_ = bare(x)[0]
                if d_ == t: continue
                if D.get(d_, {}).get('category') == 'terminal_strip':
                    for b, how in C['dom_passes'].get(n, ()):
                        if how == d_: st.append(b)
                    continue
                out.add(x)
        return out
    k_s, k_b = cfg.role(panel, 'safety_relay'), cfg.role(panel, 'bus_relay')
    do_mods = sorted((t for t in D if io(t) == 'DO'), key=cfg.num)
    # ---------------- relays: driver and what their contacts switch ----------------------------
    estop_mods = set()
    if k_s:
        for pin in ('14', '24', '34', '44'):
            for x in far(k_s, pin):
                if io(bare(x)[0]) == 'DO' and bare(x)[2].startswith('LA+'): estop_mods.add(bare(x)[0])
    drive = {}
    for t, d in D.items():
        if d['category'] != 'relay': continue
        for x in far(t, 'A1'):
            m = re.match(r'(.+?):(Output \d+)$', x)
            if m and io(m.group(1)) == 'DO': drive[t] = (m.group(1), m.group(2))
            if k_s and x.startswith(k_s + ':'): drive[t] = (k_s, x.split(':')[1])
    act = collections.defaultdict(list)
    for t, d in D.items():
        if d['category'] != 'relay' or t == k_s: continue
        for pin in d['pins']:
            if pin in ('A1', 'A2'): continue
            for x in far(t, pin):
                if D.get(bare(x)[0], {}).get('category') == 'field_device': act[t].append(x)
    # 1. E-stop coverage --------------------------------------------------------------------------
    if k_s and estop_mods:
        for t, loads in sorted(act.items()):
            if t not in drive: continue
            mod, ch = drive[t]
            if io(mod) == 'DO' and mod not in estop_mods:
                devs = sorted({bare(x)[0] for x in loads})
                add('error', 'Logic', 'estop_not_covering', f'{t} is driven by {mod} {ch} ("{lab.get((mod, ch), "")}"). {mod} field power (LA+) does not come through {k_s}, so an E-stop does not drop {t}, and {", ".join(devs)} does not go to its de-energised state in hardware, unlike the loads driven from {", ".join(sorted(estop_mods))}. Move the coil to {", ".join(sorted(estop_mods))} or feed {mod} LA+ through a {k_s} contact.', device=t)
    # 2. restart on E-stop reset ------------------------------------------------------------------
    if k_b and k_b in D:
        bus_dev = set()
        for x in far(k_b, '14') | far(k_b, 'NO'):
            dv = bare(x)[0]
            if D.get(dv, {}).get('category') == 'circuit_breaker':
                for y in far(dv, '2'): bus_dev.add(bare(y)[0])
            elif D.get(dv, {}).get('category') == 'field_device':
                bus_dev.add(dv)
        bus_dev = {d for d in bus_dev if D.get(d, {}).get('category') == 'field_device'}
        motors = sorted(d for d in bus_dev if MOTOR_RE.match(d))
        unswitched = [m for m in motors if not any(bare(x)[0] == m for ls in act.values() for x in ls)]
        if bus_dev:
            add('warning' if motors else 'review', 'Logic', 'restart_on_reset', f'On E-stop reset, {k_s} re-energises {k_b} and the loads behind it come back at once: {", ".join(sorted(bus_dev))}. '
                + (f'Motor loads {", ".join(motors)} restart unless each has its own PLC-controlled run contact' + (f'; {", ".join(unswitched)} have none in the drawing. ' if unswitched else '. ') if motors else '')
                + 'NFPA 79 9.2.5.4 / ISO 13850 require that resetting the E-stop does not by itself restart the machine. Check each device: does it resume on power return? Add a run permissive or contactor where it does.', device=k_b)
    # 3. relay contact minimum load / coil suppression -------------------------------------------
    low = []
    for t, ls in sorted(act.items()):
        mn = P(t).get('min_load_ma')
        if not mn: continue
        devs = sorted({bare(x)[0] for x in ls})
        low.append(f'{t}→{"/".join(devs)}')
    if low:
        mn = max(P(t).get('min_load_ma', 0) for t in act)
        add('warning', 'Contacts', 'contact_min_load', f'Relays with a minimum contact load switch field signals: {"; ".join(low)}. These contacts need about {mn:g} mA to stay clean ({P(low[0].split("→")[0]).get("doc", "")[:100]}). PLC/VFD inputs and dry-contact remote inputs draw a few mA, so these contacts can become unreliable in service. Use gold-flashed contacts for signal switching, or confirm each load is above the minimum.')
    nos = sorted((t for t, d in D.items() if d['category'] == 'relay' and P(t).get('suppression') is False and t in drive and io(drive[t][0]) == 'DO'), key=cfg.num)
    if nos:
        add('review', 'Contacts', 'coil_suppression', f'Relay coils with no built-in suppression driven by PLC outputs: {", ".join(nos)} ({", ".join(sorted({pn(t) for t in nos}))}). Add flyback diodes (or diode-option sockets/relays), or confirm the output module\'s inductive-load clamp rating from its user manual.')
    # 4. logic hygiene --------------------------------------------------------------------------
    unl = [f'{m} {ch}' for m in do_mods for ch in [f'Output {i}' for i in range(P(m).get('channels', 16))] if (m, ch) not in lab and far(m, ch)]
    if unl:
        add('review', 'Drawing', 'unlabelled_output', f'Used output channels with no label: {", ".join(unl)}.')
    for t, d in D.items():
        if d['category'] != 'relay' or t == k_s: continue
        if t not in drive and not (k_s and any(x.startswith(k_s + ':') for x in far(t, 'A1'))):
            add('error', 'Logic', 'coil_not_driven', f'{t} coil A1 is not driven by any PLC output or safety contact.', device=t)
        if not [p_ for p_ in d['pins'] if p_ not in ('A1', 'A2') and far(t, p_)]:
            add('warning', 'Logic', 'contacts_unused', f'{t} coil is driven but none of its contacts is used.', device=t)
    for t in sorted((x for x in D if io(x) == 'DI'), key=cfg.num):
        for i in range(P(t).get('channels', 16)):
            ch = f'Input {i}'; L = lab.get((t, ch), '')
            if L and 'SPARE' not in L.upper() and not far(t, ch):
                add('warning', 'Logic', 'di_unwired', f'{t} {ch} is labelled "{L}" but nothing is wired to it.', device=t)
    for t in sorted(x for x in D if VALVE_RE.match(x)):
        fb = [(k_[0], k_[1], v) for k_, v in lab.items() if v.upper().startswith(t) and ('OPEN' in v.upper() or 'CLOSE' in v.upper())]
        cmd = [r for r, ls in act.items() if any(bare(x)[0] == t for x in ls)]
        if cmd and len(fb) < 2:
            add('warning', 'Logic', 'valve_feedback', f'{t} is commanded by {", ".join(cmd)} but has {len(fb)} position input(s) labelled for it.', device=t)
    # 5. PE bonding -----------------------------------------------------------------------------
    pe_dev = sorted({bare(x)[0] for n in N.values() if any(bare(x)[0] in cfg.PE_BARS for x in n['pins']) for x in n['pins']} - cfg.PE_BARS)
    gnd_strips = sorted({t for t, d in D.items() if d['category'] == 'terminal_strip' and any('GND' in p_ for p_ in d['pins']) and t not in cfg.PE_BARS
                         and not any(bare(x)[0] in cfg.PE_BARS for p_ in d['pins'] if 'GND' in p_ for n in no(t, p_) for x in N[n]['pins'])}, key=cfg.num)
    add('info', 'Grounding', 'pe_bonding', f'Bonded to the {"/".join(sorted(cfg.PE_BARS))} ground bars by wire: {", ".join(pe_dev)}. Check the bonding conductors against NEC 250.122 for the largest upstream breaker.')
    if gnd_strips:
        add('review', 'Grounding', 'pe_via_rail', f'The GND levels of {", ".join(gnd_strips)} are not wired to {"/".join(sorted(cfg.PE_BARS))}; they reach earth only through the PE foot of the terminal blocks clamping the DIN rail. Make sure each DIN rail is screwed to the bonded back panel on bare metal (or add a rail-to-bar bond), and treat the rail as part of the EGC path.')
    # 6. bundled ampacity ---------------------------------------------------------------------------
    ds = cfg.load(f'{panel}_dschecks.json')
    acload = {r['breaker']: r['load'] for r in ds['ac_breakers']}
    hot = []
    for w in g['wires']:
        a = w['gauge']
        if a not in AMP75: continue
        p = C['prot'].get(w['net'])
        if not p: continue
        brk = min(p, key=p.get); load = acload.get(brk)
        if not load: continue
        ends_dev = {e.get('device') for e in w['ends']}
        if not (brk in ends_dev or (k_b and k_b in ends_dev)): continue
        if brk == cfg.MAIN_BREAKER and ends_dev & (set(C['rating']) - {brk}) and brk not in ends_dev: continue
        for f_, lbl in ((0.7, '7-9'), (0.5, '10-20')):
            if load > AMP75[a] * f_:
                hot.append((w['number'], a, round(load, 1), AMP75[a], lbl, f_)); break
    if hot:
        add('review', 'Ampacity', 'bundled_ampacity', 'Wires whose continuous load would exceed their 75 °C ampacity if bundled with many current-carrying conductors (NEC 310.15(C)(1) derating): ' + '; '.join(f'wire {n} AWG {a} carries {l} A vs {amp} A × {f:.0%} with {lb} conductors' for n, a, l, amp, lb, f in hot) + '. UL 508A sizes internal wiring by Table 28.1 without bundle derating, so this is a check for packed wiring ducts, not a code failure.')
    else:
        add('info', 'Ampacity', 'bundled_ampacity', 'No conductor exceeds its 75 °C ampacity even with 50 % bundle derating.')
    # 7. spare capacity -----------------------------------------------------------------------------
    mods = sorted((t for t, d in D.items() if d['category'] == 'plc_io_module'), key=cfg.num)
    rows = []
    for m in mods:
        kind_ = 'Output' if io(m) in ('DO', 'AO') else 'Input'
        n_ch = P(m).get('channels', 16)
        used = 0
        for i in range(n_ch):
            ch = f'{kind_} {i}' if io(m) in ('DI', 'DO') else f'{kind_} {i}+'
            if any(D.get(bare(x)[0], {}).get('category') in ('field_device', 'relay') for x in far(m, ch)): used += 1
        rows.append((m, pn(m), used, n_ch))
    by = collections.defaultdict(lambda: [0, 0])
    for m, p_, u, n_ in rows: by[p_][0] += u; by[p_][1] += n_
    spare_ptcb = [b for b in C['rating'] if P(b).get('kind') == 'ptcb' and not any(D.get(bare(x)[0], {}).get('category') not in ('terminal_strip', 'circuit_breaker') for x in far(b, '2.1'))]
    ctrl = [t for t, d in D.items() if d['category'] == 'plc_controller']
    lim = max([P(c).get('max_local_modules', 0) for c in ctrl] or [0])
    add('info', 'Spare capacity', 'spares', 'I/O used / installed: ' + ', '.join(f'{p_} {u}/{n_} ({1 - u / n_:.0%} spare)' for p_, (u, n_) in sorted(by.items()) if n_) + (f'. Controller slots: {len(mods)} of {lim}' if lim else '') + f'. Electronic-breaker channels with no load: {", ".join(sorted(spare_ptcb, key=cfg.num)) or "none"}. Supplies: see psu_load.')
    # 8. wire-number gaps -----------------------------------------------------------------------------
    nums = sorted(int(w['number']) for w in g['wires'] if str(w['number']).isdigit())
    if nums:
        gaps = [(a + 1, b - 1) for a, b in zip(nums, nums[1:]) if b - a > 1]
        big = [f'{a}-{b}' if a != b else str(a) for a, b in gaps]
        add('info', 'Drawing', 'wire_number_gaps', f'Wire numbers run {nums[0]}-{nums[-1]} with {len(nums)} used; unused numbers: {", ".join(big[:25])}{" …" if len(big) > 25 else ""}. Gaps are normal after revisions; check that field-wiring documents do not still use retired numbers.')
    F.sort(key=lambda f: (cfg.SEV[f['severity']], f['category'], f['rule']))
    cfg.dump(dict(panel=panel, findings=F, io_spare=rows), f'{panel}_deep.json')
    return F

def signatures(p):
    checks.run(p); C = checks.CTX; D = C['D']; N = C['nets']
    dp, ret = C['dom_passes'], C['returns']
    keep = ('field_device', 'plc_io_module', 'plc_controller', 'hmi', 'router', 'module', 'ethernet_switch', 'power_supply', 'enclosure_ac', 'surge_protector')
    out = {}
    for b in C['rating']:
        st = list(C['nets_of'](b, '2') | C['nets_of'](b, '2.1')); seen = set(); devs = set()
        blk = C['nets_of'](b, '1') | C['nets_of'](b, '1.1')
        while st:
            n = st.pop()
            if n in seen or n in ret or n in blk: continue
            seen.add(n)
            for x in N[n]['pins']:
                if D.get(bare(x)[0], {}).get('category') in keep: devs.add(re.sub(r'\[.*', '', x.split(':')[0]))
            for b2, how in dp.get(n, ()): st.append(b2)
        pn_ = (D[b].get('pn') or [''])[0]
        out[b] = (frozenset(devs), C['rating'][b], pn_, bool(cfg.part(pn_).get('ac_branch')))
    return out, D

def diff(a, b):
    """Function-based comparison of two sister panels."""
    F = []
    def add(sev, rule, msg): F.append(dict(severity=sev, category=f'{a} vs {b}', rule=rule, source='deep', message=msg))
    sa, Da = signatures(a); Na = checks.CTX['nets']; sb, Db = signatures(b); Nb = checks.CTX['nets']
    def nb(Dx, Nx, t):
        return {re.sub(r'\[.*', '', bare(x)[0]) for n in Nx.values() if any(bare(p)[0] == t for p in n['pins']) for x in n['pins']
                if Dx.get(bare(x)[0], {}).get('category') in ('field_device', 'relay', 'plc_io_module')}
    for bn, (dn, rn, pn_, ac) in sorted(sa.items(), key=lambda kv: cfg.num(kv[0])):
        cand = [kv for kv in sb.items() if kv[1][3] == ac]
        if not cand or not dn: continue
        bs, (ds_, rs_, ps_, _) = max(cand, key=lambda kv: len(kv[1][0] & dn) / (len(kv[1][0] | dn) or 1))
        j = len(ds_ & dn) / (len(ds_ | dn) or 1)
        if j >= 0.5 and (rn != rs_ or pn_[:3] != ps_[:3]):
            add('review', 'breaker_diff', f'Same circuit, different protection: {a} {bn} {pn_} {rn:g} A vs {b} {bs} {ps_} {rs_:g} A (feeds {", ".join(sorted(dn & ds_))[:160]}). Check which one is right against the load (breaker_load / ptcb_load).')
    fa = {t for t, d in Da.items() if d['category'] in ('field_device', 'plc_io_module', 'relay', 'circuit_breaker', 'terminal_strip')}
    fb = {t for t, d in Db.items() if d['category'] in ('field_device', 'plc_io_module', 'relay', 'circuit_breaker', 'terminal_strip')}
    _k = lambda t: (re.sub(r"\d", "", t), cfg.num(t))
    only_a = ", ".join(sorted(fa - fb, key=_k)) or "none"; only_b = ", ".join(sorted(fb - fa, key=_k)) or "none"
    add('info', 'structure_diff', f'Only in {a}: {only_a}. Only in {b}: {only_b}. Tag numbers of breakers and relays may differ for the same function, so compare by function, not tag.')
    fam = []
    for t in sorted(set(Da) & set(Db), key=cfg.num):
        if Da[t]['category'] != 'terminal_strip': continue
        pa = sorted(p for p in Da[t].get('pn') or [] if cfg.part(p).get('kind') == 'terminal')
        pb = sorted(p for p in Db[t].get('pn') or [] if cfg.part(p).get('kind') == 'terminal')
        A_, B_ = nb(Da, Na, t), nb(Db, Nb, t)
        same_job = len(A_ & B_) / (len(A_ | B_) or 1) >= 0.4
        if pa and pb and set(pa) != set(pb) and same_job: fam.append(f'{t}: {"/".join(pa)} vs {"/".join(pb)}')
    if fam:
        add('review', 'terminal_family_diff', f'Same strip doing the same job, different terminal parts ({a} vs {b}): {"; ".join(fam)}. Fine if intended, but stock and jumpers differ.')
    return F

if __name__ == '__main__':
    for p in sys.argv[1:] or cfg.PANELS:
        print('=====', p)
        for f in run(p): print(' ', f['severity'].upper(), f['category'], f['rule'], '|', f['message'][:240])
    allf = []
    for a, b in cfg.J.get('compare', []):
        allf += diff(a, b)
    cfg.dump(allf, 'diff_findings.json')
    for f in allf: print(' ', f['severity'].upper(), f['rule'], '|', f['message'][:240])
