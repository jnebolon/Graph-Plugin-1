"""Datasheet-driven checks: breaker and contact loads, supply voltage, coil voltage, DO module load,
24 V DC load budget per electronic breaker and per supply, actuator stroke current, 4-20 mA loop
voltage budget.

Every device fact comes from parts.json (with its PDF Swallow doc reference) or from job.json
(ac_fla = full-load amps printed on the drawing, tag_loads / load_overrides for field devices that
are not in the panel BOM). Values with "estimate": true are reported as estimates.
"""
import re, sys, os, json, collections
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import cfg, checks
from checks import bare

J = cfg.J
SUPPLY_PINS = set(J.get('supply_pins', ['A1', '+', 'V+', 'DC+', 'p1', '2', '3', 'L+', '24V']))
MOTOR_RE = re.compile(J.get('motor_tag_regex', r'^(P|M|B)-'))
DC_ONLY_RE = re.compile(J['dc_only_tag_regex']) if J.get('dc_only_tag_regex') else None

def ac_fla():
    out = {}
    for t, v in J.get('ac_fla', {}).items():
        out[t] = (v, None) if isinstance(v, (int, float)) else (v['amps'], set(v.get('pins', [])))
    return out

def dc_load_for(t, d, panel):
    """(amps, basis, estimate, transient) for one device, or None. Order: job.json load_overrides,
    then the part's dc_load_a (BOM part number), then job.json tag_loads patterns."""
    if any(x.get('tag') == t and x.get('panel', panel) == panel for x in J.get('load_overrides', [])):
        return cfg.tag_loads(t, panel)
    P = cfg.first_part(d)
    if P.get('dc_load_a') is not None:
        return (P['dc_load_a'], P.get('doc', P.get('pn')), P.get('estimate', False), P.get('transient', False))
    return cfg.tag_loads(t, panel)

def run(panel):
    checks.run(panel)
    C = checks.CTX; g = C['g']; D = C['D']; nets = C['nets']; nets_of = C['nets_of']
    rating = C['rating']; returns = C['returns']; dp = C['dom_passes']
    F = []
    def add(sev, rule, msg, **kw): F.append(dict(severity=sev, rule=rule, message=msg, source='datasheet', **kw))
    pn = lambda t: (D.get(t, {}).get('pn') or [''])[0]
    used_docs = {}

    def downstream(starts, block):
        seen = set(); st = list(starts)
        while st:
            n = st.pop()
            if n in seen or n in returns or n in block: continue
            seen.add(n)
            for b, _ in dp.get(n, ()): st.append(b)
        return seen
    def brk_down(b):
        outs = set().union(*[nets_of(b, p) for p in ('2', '2.1', '2.2')])
        ins = set().union(*[nets_of(b, p) for p in ('1', '1.1', '1.2')])
        return downstream(outs, ins - outs)
    def devices_on(netset):
        out = collections.defaultdict(set)
        for n in netset:
            for p in nets[n]['pins']:
                d_, f_, pin = bare(p); out[d_].add(pin)
        return out

    FLA = ac_fla()
    # ---------------- AC: breaker and contact loads from drawing FLA ---------------------------
    ac_brk = [b for b in rating if set().union(*[nets_of(b, p) for p in ('2',)]) & C['ac_dom']]
    ac_rows = []
    for b in sorted(ac_brk, key=cfg.num):
        on = devices_on(brk_down(b))
        loads = {t: a for t, (a, pins) in FLA.items() if t in on and (pins is None or pins & on[t])}
        tot = sum(loads.values())
        r = rating[b]; ac_rows.append((b, r, tot, loads))
        if not loads: continue
        detail = ', '.join(f'{k} {v:g} A' for k, v in sorted(loads.items()))
        if tot > r:
            add('error', 'breaker_load', f'{b} ({r:g} A) supplies {tot:.2f} A of drawn FLA ({detail}). The connected load exceeds the breaker rating, so it will trip when everything runs.', device=b)
        elif tot > 0.8 * r:
            add('warning', 'breaker_load', f'{b} ({r:g} A) supplies {tot:.2f} A of drawn FLA ({detail}) = {tot / r:.0%} of rating. These run continuously, and UL 508A/NEC size continuous loads at 125 % (≤80 % of the breaker).', device=b)
    for t, d in D.items():
        if d['category'] != 'relay': continue
        P = cfg.part(pn(t)); cap = P.get('contact_a')
        for com, no_ in (('11', '14'), ('COM', 'NO'), ('21', '24')):
            cn, nn = nets_of(t, com), nets_of(t, no_)
            if not cn or not nn or not (cn & C['ac_dom']): continue
            on = devices_on(downstream(nn, cn))
            loads = {k: a for k, (a, pins) in FLA.items() if k in on}
            tot = sum(loads.values())
            if not loads or cap is None: continue
            motors = [k for k in loads if MOTOR_RE.match(k)]
            detail = ', '.join(f'{k} {v:g} A' for k, v in sorted(loads.items()))
            sev = 'error' if tot > cap else 'warning' if tot > 0.75 * cap or motors else 'info'
            hp = '' if P.get('motor_rating', True) else ' the datasheet gives no HP/inductive rating, so confirm a motor rating or use a contactor.'
            add(sev, 'contact_rating', f'{t} contact {com}-{no_} ({pn(t)}, {cap:g} A general-purpose rating; {P.get("doc", "")}) switches {tot:.2f} A of AC load ({detail}).'
                + (f' That includes motor loads ({", ".join(motors)}) and any ballast/compressor inrush;{hp}' if motors else ''), device=t)
    if J.get('panel_fla'):
        tot_all = sum(a for a, _ in FLA.values())
        add('info', 'panel_fla', f'Drawn load FLAs sum to {tot_all:.2f} A; the nameplate says {J["panel_fla"]} A. Difference {J["panel_fla"] - tot_all:.2f} A: loads without an FLA on the drawing.')

    # ---------------- DC-only devices must not reach the AC domain ------------------------------
    if DC_ONLY_RE:
        for t in D:
            if DC_ONLY_RE.match(t) and any(nets_of(t, p) & C['ac_dom'] for p in D[t]['pins']):
                add('error', 'supply_voltage', f'{t} terminals reach the AC domain, but it is a DC-only device.', device=t)

    # ---------------- relay coils: voltage + DO channel load ----------------------------------
    do_load = collections.defaultdict(float); do_ch = collections.defaultdict(list)
    def is_do(t_): return cfg.io_kind(t_, D.get(t_)) == 'DO'
    for t, d in D.items():
        if d['category'] != 'relay': continue
        for nid in nets_of(t, 'A1'):
            if nid in C['ac_dom'] and cfg.part(pn(t)).get('coil_vdc'):
                add('error', 'coil_voltage', f'{t} coil A1 is on the AC domain but the part has a {cfg.part(pn(t))["coil_vdc"]} V DC coil.', device=t)
            for p in nets[nid]['pins']:
                d_, f_, pin = bare(p)
                if is_do(d_) and pin.startswith('Output'):
                    ld = dc_load_for(t, d, panel)
                    do_load[d_] += ld[0] if ld else 0.05; do_ch[(d_, pin)].append(t)
    for (m, ch), ks in do_ch.items():
        if len(ks) > 1:
            add('review', 'do_channel', f'{m} {ch} drives {len(ks)} coils ({", ".join(ks)}).', device=m)
    for m, a in do_load.items():
        P = cfg.part(pn(m)); lim_ch = P.get('la_per_ch_a'); lim_m = P.get('la_module_a')
        sev = 'error' if lim_m and a > lim_m else 'info'
        add(sev, 'do_module_load', f'{m}: relay coils on its outputs draw about {a * 1000:.0f} mA in total'
            + (f', against {lim_ch:g} A per channel and {lim_m:g} A per module ({P.get("doc", "")}).' if lim_m else '.'), device=m)

    # ---------------- DC: per-breaker and per-PSU load budget ---------------------------------
    dc_brk = [b for b in rating if b not in ac_brk]
    mods = [t for t, d in D.items() if d['category'] == 'plc_io_module']
    ctrl = [t for t, d in D.items() if d['category'] == 'plc_controller']
    n_mod = collections.Counter(pn(t) for t in mods)
    mod_a = sum(cfg.part(pn(c)).get('mod_ma', 0) for c in ctrl) / 1000 + sum(cfg.part(pn(t)).get('mod_ma', 0) for t in mods) / 1000
    sa_a = sum(cfg.part(pn(t)).get('sa_ma', 0) for t in mods) / 1000
    brk_rows = []; assigned = {}
    for b in sorted(dc_brk, key=cfg.num):
        on = devices_on(brk_down(b))
        items = []
        for c in ctrl:
            if c in on and any(p.startswith('MOD') for p in on[c]):
                items.append((f'{c} MOD bus', mod_a, f'{pn(c)} + {len(mods)} modules (parts.json mod_ma)', False, False))
            if c in on and any(p.startswith('SA') for p in on[c]):
                items.append((f'{c} SA bus', sa_a, ' + '.join(f'{n}×{k}' for k, n in sorted(n_mod.items())) + ' (parts.json sa_ma)', False, False))
        for t, pins in on.items():
            d = D.get(t, {})
            if t in ctrl or d.get('category') in ('terminal_strip', 'circuit_breaker', 'plc_io_module', 'power_supply', 'surge_protector'): continue
            ld = dc_load_for(t, d, panel)
            if not ld: continue
            if not pins & SUPPLY_PINS: continue
            assigned.setdefault(t, b)
            items.append((t, ld[0], ld[1] or 'no datasheet; estimate', ld[2], ld[3]))
        for m in [x for x in on if is_do(x) and any(p.startswith('LA+') for p in on[x])]:
            items.append((f'{m} LA (relay coils)', do_load.get(m, 0.0), 'coil loads summed from parts.json', True, False))
        tot = sum(i[1] for i in items)
        steady_b = tot - sum(i[1] for i in items if i[4])
        brk_rows.append(dict(breaker=b, rating=rating[b], load=round(tot, 3), items=[dict(device=i[0], amps=round(i[1], 3), basis=i[2], estimate=i[3], transient=i[4]) for i in items]))
        if items and steady_b > rating[b]:
            add('error', 'ptcb_load', f'{b} ({rating[b]:g} A) feeds about {tot:.2f} A: ' + ', '.join(f'{i[0]} {i[1]:.2f} A' for i in items) + '.', device=b)
        elif items and steady_b > 0.8 * rating[b]:
            add('warning', 'ptcb_load', f'{b} ({rating[b]:g} A) feeds about {steady_b:.2f} A steady ({steady_b / rating[b]:.0%}): ' + ', '.join(f'{i[0]} {i[1]:.2f} A' for i in items) + '.', device=b)
    # transient loads (actuators): simultaneous stroke behind the same electronic breakers
    trans = {}
    for t in D:
        ld = dc_load_for(t, D[t], panel)
        if ld and ld[3]: trans[t] = ld
    if trans:
        groups = collections.defaultdict(list)
        for t in trans:
            fs = tuple(sorted(b for b in dc_brk if cfg.part(pn(b)).get('kind') == 'ptcb' and devices_on(brk_down(b)).get(t, set()) & SUPPLY_PINS))
            groups[fs].append(t)
        for feeders, ts in sorted(groups.items()):
            feeders = list(feeders)
            if not feeders: continue
            tot = sum(trans[t][0] for t in ts); lim = min(rating[b] for b in feeders)
            add('review' if tot > 0.8 * lim else 'info', 'actuator_load',
                f'{len(ts)} actuators ({", ".join(sorted(ts))}) draw {tot:.1f} A if they stroke together ({trans[ts[0]][1]}). They run from {", ".join(f"{b} ({rating[b]:g} A)" for b in feeders)}: {tot / lim:.0%} of the setting while they move.', device=feeders[0])
    # PSU budget
    psu_rows = []
    for ps in [t for t, d in D.items() if d['category'] == 'power_supply']:
        P = cfg.part(pn(ps)); cap = P.get('capacity_a')
        start = nets_of(ps, '+'); seen = set(start); st = list(start); feeds = set()
        while st:
            n = st.pop()
            for p in nets[n]['pins']:
                d_, f_, pin = bare(p)
                if D.get(d_, {}).get('category') == 'circuit_breaker' and pin.startswith('1'):
                    feeds.add(d_)
                    for n2 in nets_of(d_, '2') | nets_of(d_, '2.1'):
                        if n2 not in seen: seen.add(n2); st.append(n2)
        rows = [r for r in brk_rows if r['breaker'] in feeds]
        devs = {}
        for r in rows:
            for it in r['items']: devs.setdefault(it['device'], (it['amps'], it['transient']))
        tot = sum(a for a, _ in devs.values()); steady = tot - sum(a for a, tr in devs.values() if tr)
        psu_rows.append(dict(psu=ps, pn=pn(ps), cap=cap, steady=round(steady, 2), peak=round(tot, 2), breakers=sorted(feeds)))
        if cap:
            sev = 'error' if tot > cap else 'warning' if tot > 0.8 * cap else 'info'
            add(sev, 'psu_load', f'{ps} ({pn(ps)}, {cap} A): estimated load {steady:.2f} A steady, {tot:.2f} A with every actuator moving, across {len(rows)} breakers. '
                + ('Within rating.' if tot <= 0.8 * cap else 'Above 80 % of rating.') + ' Electronic-breaker trip settings sum higher, but those are limits, not load.', device=ps)
        else:
            add('review', 'psu_load', f'{ps} ({pn(ps) or "no part number"}): no capacity in parts.json, so its load ({steady:.2f} A steady) is not checked.', device=ps)
    # ---------------- 4-20 mA loop voltage budget (2-wire transmitters) -------------------------
    ai_r = max([cfg.part(pn(t)).get('input_ohm_max', 0) for t in mods] or [0]) or 250
    vsup = J.get('dc_supply_v', 24.0); vdrop = J.get('breaker_drop_v', 0.1)
    loop_parts = {}
    for t in D:
        tl = next((x for x in J.get('tag_loads', []) if re.match(x['pattern'], t) and x.get('panel', panel) == panel and x.get('part')), None)
        P = cfg.part(tl['part']) if tl else cfg.first_part(D[t])
        if P.get('loop', {}).get('wires') == 2: loop_parts.setdefault(P['pn'], (P, []))[1].append(t)
    for k, (P, ts) in sorted(loop_parts.items()):
        L = P['loop']; v = vsup - vdrop - L['ma'] / 1000 * ai_r; margin = v - L['vmin']
        add('info' if margin > 1 else 'warning' if margin > 0 else 'error', 'loop_budget',
            f'2-wire {k} loops ({", ".join(sorted(ts))}): {vsup:.1f} V − {vdrop:.1f} V − {L["ma"]:g} mA × {ai_r:g} Ω = {v:.2f} V at the transmitter against a {L["vmin"]:g} V minimum ({P.get("doc", "")}); {margin:.2f} V of margin, i.e. ≤ {max(margin, 0) / (L["ma"] / 1000):.0f} Ω of loop cable.')
    F.sort(key=lambda f: (cfg.SEV[f['severity']], f['rule']))
    sources = {p_: v['doc'] for p_, v in cfg.PARTS.items() if v.get('doc')}
    out = dict(panel=panel, findings=F, ac_breakers=[dict(breaker=b, rating=r, load=round(t, 2), loads=l) for b, r, t, l in ac_rows],
               dc_breakers=brk_rows, psus=psu_rows, sources=sources)
    cfg.dump(out, f'{panel}_dschecks.json')
    return out

if __name__ == '__main__':
    for p in sys.argv[1:] or cfg.PANELS:
        o = run(p); print('=====', p)
        for f in o['findings']: print(' ', f['severity'].upper(), f['rule'], '|', f['message'][:240])
