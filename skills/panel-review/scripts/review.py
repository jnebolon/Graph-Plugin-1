"""Design review checks beyond wiring rules: SCCR, coordination, heat, BOM accessories, controller
limits, analog commons, E-stop circuit, shields, branch-protection listing, E3 signal-name collisions.

Generic and data-driven: device facts come from parts.json, roles from job.json. Judgement items that
need a person to read a datasheet (interface types, terminal diagrams, options) are not computed
here; record them in findings_manual.json (see references/check-catalogue.md).
"""
import re, sys, os, json, collections
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import cfg, checks
from checks import bare
from bom import parse_bom

SB4 = {'power_supply': 5, 'relay': 5, 'terminal_strip': 10, 'circuit_breaker': 5, 'surge_protector': 5, 'disconnect': 5, 'enclosure_ac': 5}
CURVE = {'B': (3, 5), 'C': (5, 10), 'D': (10, 20), 'K': (8, 14), 'Z': (2, 3)}

def run(panel):
    checks.run(panel)
    C = checks.CTX; g = C['g']; D = C['D']; N = C['nets']; no = C['nets_of']
    F = []
    def add(sev, cat, rule, msg, **kw): F.append(dict(severity=sev, category=cat, rule=rule, message=msg, source='review', **kw))
    pn_of = lambda t: (D.get(t, {}).get('pn') or [''])[0]
    P = lambda t: cfg.part(pn_of(t))
    J = cfg.J
    on_ac = lambda t: any(n in C['ac_dom'] for p in D[t]['pins'] for n in no(t, p))

    # ================= 1. SCCR (UL 508A SB4) =====================================================
    rows = {}
    for t, d in D.items():
        if d['category'] not in SB4 or not on_ac(t): continue
        p = P(t); k = pn_of(t) or t
        ka = p.get('sccr_ka'); basis = p.get('doc', '') if ka else f'no SCCR in parts.json; UL 508A Table SB4.1 default {SB4[d["category"]]} kA for {d["category"].replace("_", " ")}'
        ka = ka or SB4[d['category']]
        rows.setdefault((k, ka, basis), []).append(t)
    if rows:
        lowest = min(k[1] for k in rows)
        weakest = sorted({f'{k[0]} ({", ".join(sorted(v, key=cfg.num)[:4])})' for k, v in rows.items() if k[1] == lowest})
        name = J.get('nameplate', {}).get('sccr_ka')
        sev = 'error' if name and name > lowest else 'info'
        add(sev, 'Fault current', 'sccr', f'Panel SCCR by UL 508A SB4: the lowest power-circuit rating is {lowest:g} kA ({"; ".join(weakest)}).'
            + (f' The nameplate says {name:g} kA, ' + ('which is higher than the weakest component: the panel rating is not supported.' if sev == 'error' else 'which agrees.') if name else ' No nameplate SCCR in job.json.')
            + ' Ratings used: ' + '; '.join(f'{k[0]} {k[1]:g} kA ({k[2][:90]})' for k in sorted(rows, key=lambda k: k[1])) + '. Isolated 24 V secondaries are excluded.')
    # ================= 2. Coordination ==============================================================
    curves = {t: (P(t)['curve'], P(t)['rating_a']) for t in C['rating'] if P(t).get('curve') and P(t).get('rating_a')}
    up = cfg.MAIN_BREAKER
    if up in curves:
        downstream = [t for t in curves if t != up and any(n in no(up, '2') for n in no(t, '1'))]
        uc, ua = curves[up]; umin = CURVE[uc][0] * ua
        rows_ = []
        for t in sorted(downstream, key=cfg.num):
            c, a = curves[t]; dmax = CURVE[c][1] * a
            rows_.append((t, c, a, dmax, dmax <= umin))
        bad = [r for r in rows_ if not r[4]]
        add('review' if bad else 'info', 'Coordination', 'ac_selectivity',
            f'{up} ({uc}{ua:g}) trips instantaneously from {umin:g} A. Downstream breakers clear instantaneously by: ' + ', '.join(f'{t} {c}{a:g} ≤{dm:g} A' for t, c, a, dm, ok in rows_) + '. '
            + (f'{", ".join(r[0] for r in bad)} can still be in its magnetic band when {up} trips, so a fault or inrush on that circuit can open {up} and drop everything behind it. Miniature breakers in series are only selective at low fault currents; if uptime matters, change the curve or feed critical loads ahead of {up}.' if bad else f'All are below {up}\'s magnetic threshold.'), device=up)
    ptcb = [t for t in C['rating'] if P(t).get('kind') == 'ptcb']
    psus = [t for t, d in D.items() if d['category'] == 'power_supply']
    if ptcb and psus:
        top = max(C['rating'][t] for t in ptcb)
        weak = [(s, P(s).get('boost_a') or P(s).get('capacity_a')) for s in psus]
        bad = [s for s, a in weak if a and a < 2 * top]
        add('review' if bad else 'info', 'Coordination', 'dc_selectivity',
            f'24 VDC: electronic breakers trip fast above 2 × setting ({P(ptcb[0]).get("doc", "")[:80]}). The largest setting is {top:g} A, so each supply must deliver ≥{2 * top:g} A briefly: '
            + ', '.join(f'{s} {a:g} A' for s, a in weak if a) + '. ' + (f'{", ".join(bad)} cannot, so a short may collapse the 24 V bus instead of tripping one channel.' if bad else 'All can, so a short trips one channel without collapsing the bus.'))
        add('review', 'Coordination', 'ptcb_in_minus', 'Electronic-breaker rows need the supply 0 V on IN- so the electronics are powered, and load currents must not return through IN-. Confirm the IN- bridge runs through each whole row and that no load returns land on IN-. Rows: ' + ', '.join(sorted(ptcb, key=cfg.num)[:12]) + ('…' if len(ptcb) > 12 else '') + '.')
    # ================= 3. Heat ======================================================================
    dss = cfg.load(f'{panel}_dschecks.json')
    heat = collections.Counter()
    for t, d in D.items():
        p = P(t)
        if p.get('heat_w') and not p.get('door_mounted'): heat[f'{pn_of(t)}'] += p['heat_w']
    for ps in dss['psus']:
        eff = cfg.part(ps['pn']).get('efficiency', 0.92)
        heat[f'{ps["psu"]} losses at {ps["steady"]:.1f} A'] += ps['steady'] * 24 * (1 / eff - 1) + 2
    heat['breakers, relays, terminals (I²R estimate)'] += J.get('heat_misc_w', 12)
    tot_w = sum(heat.values()); cool = J.get('enclosure_cooling_btuh')
    add('info', 'Heat', 'heat_load', f'Estimated internal heat: {tot_w:.0f} W ({tot_w * 3.412:.0f} BTU/hr): ' + ', '.join(f'{k} {v:.1f} W' for k, v in heat.most_common()) + '. '
        + (f'The enclosure cooling removes {cool} BTU/hr, so internal heat uses about {tot_w * 3.412 / cool:.0%} of it; the rest is for solar and ambient gain.' if cool else 'No enclosure cooling capacity in job.json.')
        + ' Door-mounted devices are excluded. Needs enclosure size, site ambient and sun exposure to finish.')
    # ================= 4. BOM count, accessories ===================================================
    bom = parse_bom(cfg.job_path(cfg.panel(panel)['bom']))
    bq = collections.Counter()
    for r in bom: bq[r['pn']] += int(r['qty'] or 0)
    pos_by_pn = collections.Counter()
    for t, d in D.items():
        if d['category'] != 'terminal_strip': continue
        nums = {re.match(r'(\d+)', x).group(1) for x in d['pins'] if re.match(r'\d+', x) and 'DC' not in x}
        main = [p for p in d.get('pn') or [] if cfg.part(p).get('count_positions')]
        for p in main[:1]: pos_by_pn[p] += len(nums)
    mism = [(p, bq[p], n) for p, n in pos_by_pn.items() if bq.get(p) is not None and bq[p] < n]
    extra = [(p, bq[p], n) for p, n in pos_by_pn.items() if bq.get(p, 0) > n]
    add('error' if mism else 'info', 'BOM', 'terminal_count', ('Terminal blocks short in the BOM: ' + ', '.join(f'{p} BOM {q} < {n} drawn' for p, q, n in mism) + '. ' if mism else 'Terminal-block quantities cover every drawn position. ')
        + ('Spares in BOM: ' + ', '.join(f'{p} {q} vs {n} drawn' for p, q, n in extra) + '.' if extra else ''))
    need = collections.Counter(); why = collections.defaultdict(list)
    for t, d in D.items():
        for acc, n in (P(t).get('requires') or {}).items(): need[acc] += n; why[acc].append(t)
    short = [(a, n, bq.get(a, 0)) for a, n in need.items() if bq.get(a, 0) < n]
    if need:
        add('error' if short else 'info', 'BOM', 'accessories', ('Accessories short in the BOM: ' + ', '.join(f'{a} needs {n}, BOM has {q}' for a, n, q in short) + '. ' if short else '')
            + 'Required accessories (parts.json "requires"): ' + ', '.join(f'{a} {need[a]} needed / {bq.get(a, 0)} in BOM ({", ".join(sorted(why[a], key=cfg.num)[:6])})' for a in sorted(need)) + '.')
    # ================= 5. Controller limits, analog commons ======================================
    mods = [t for t, d in D.items() if d['category'] == 'plc_io_module']
    for c in [t for t, d in D.items() if d['category'] == 'plc_controller']:
        p = P(c); lim = p.get('max_local_modules')
        msg = f'{c} ({pn_of(c)}): {len(mods)} local I/O modules' + (f' of {lim} allowed' if lim else '') + '.'
        bus = list({i['device']: i for r in dss['dc_breakers'] for i in r['items'] if i['device'].startswith(c + ' ')}.values())
        if bus: msg += ' ' + ', '.join(f'{i["device"]} {i["amps"]:.2f} A' for i in bus) + '.'
        add('error' if lim and len(mods) > lim else 'info', 'PLC', 'controller_limits', msg + (f' ({p.get("doc", "")[:90]})' if p.get('doc') else ''), device=c)
    open_minus = []; cm_mods = []
    for t in mods:
        p = P(t)
        if not p.get('common_minus'): continue
        cm_mods.append(t)
        for k_ in range(p.get('channels', 8)):
            pin = f'Input {k_}-'
            if pin not in D[t]['pins'] or all(all(bare(x)[0] == t for x in N[n]['pins']) for n in no(t, pin)): open_minus.append(f'{t}:{pin}')
    if cm_mods:
        add('warning' if open_minus else 'info', 'PLC', 'ai_series',
            f'{len(open_minus)} analog "Input n-" terminals on {", ".join(sorted(cm_mods))} are left unconnected, relying on the module\'s inputs being internally common (single-ended). '
            f'{P(cm_mods[0]).get("doc", "")[:140]}. A differential variant of the module would leave those channels with no return path, so they would read nothing. Order the single-ended series, or add the returns.')
    # ================= 6. E-stop / safety circuit ====================================================
    k = cfg.role(panel, 'safety_relay'); kb = cfg.role(panel, 'bus_relay')
    if k and k in D:
        pk = P(k)
        rp = pk.get('reset_pins')
        if rp and len(rp) == 2:
            a_, b_ = rp
            s_n = no(k, b_); t_n = no(k, a_)
            reset_dev = [p for n in s_n for p in N[n]['pins'] if not p.startswith(k + ':')]
            partner = {'4': '3', '3': '4', '14': '13', '13': '14', '24': '23', '23': '24'}
            other = []
            for p in reset_dev:
                dv, f, pin = bare(p)
                for n2 in no(dv, partner.get(pin, '')): other += [x for x in N[n2]['pins'] if x.startswith(k + ':') or D.get(bare(x)[0], {}).get('category') == 'circuit_breaker']
            from_test = any(x.startswith(f'{k}:{a_}') for x in other)
            if reset_dev and not from_test:
                add('warning', 'Safety', 'psr_reset_wiring', f'{k} ({pn_of(k)}) monitored start: the datasheet wires the reset button between {a_} and {b_} ({pk.get("doc", "")[:80]}). The drawing wires {", ".join(reset_dev)} between {", ".join(sorted(set(other))) or "?"} and {b_}. Check against the maker\'s application example and test at FAT; a plain +24 V on {b_} may not be accepted as a monitored start, or may defeat start-button monitoring.', device=k)
        if kb and kb in D:
            pb = P(kb)
            fb = any(x.startswith(kb + ':') for n in no(k, rp[1] if rp else 'S34') for x in N[n]['pins'])
            if pb.get('force_guided') is False and not fb:
                add('warning', 'Safety', 'psr_feedback', f'{k} drives the coil of {kb} ({pn_of(kb)}), which switches the AC loads behind it. {kb} is a general-purpose relay without force-guided contacts, and none of its contacts are fed back into the {k} start path. A welded {kb} contact would not be detected. If the E-stop must de-energise these loads at a defined safety level, use a force-guided safety contactor with feedback.', device=kb)
    # ================= 7. Shields, branch protection ================================================
    shields = sorted((t for t in D if re.match(r'^SH\d', t)), key=cfg.num)
    if shields:
        both = [t for t in shields if sum(1 for p in D[t]['pins'] for n in no(t, p) if any(D.get(bare(x)[0], {}).get('category') == 'field_device' for x in N[n]['pins'])) > 0]
        add('warning' if both else 'info', 'Comms', 'shields', f'{len(shields)} cable shields ({", ".join(shields)}). ' + (f'{", ".join(both)} also connect at the field device: grounded at both ends.' if both else 'Each is drained in the panel only, which is correct single-point grounding. Keep the field end cut back and insulated.'))
    acb = [t for t in C['rating'] if any(n in C['ac_dom'] for n in no(t, '2'))]
    supp = [t for t in acb if P(t).get('listing') == 'UL 1077']
    unk = [t for t in acb if not P(t).get('listing')]
    if unk:
        add('review', 'UL 508A', 'branch_protection', f'Listing (UL 489 / UL 1077) unknown for AC branch devices {", ".join(sorted(unk, key=cfg.num))}; add "listing" to parts.json.')
    elif acb:
        msg = (f'{", ".join(supp)} are UL 1077 supplementary protectors on AC branch circuits; branch circuits need UL 489 breakers or fuses.' if supp
               else f'All AC branch breakers ({", ".join(sorted(acb, key=cfg.num))}) are UL 489 listed. UL 1077 devices elsewhere sit only on isolated 24 V outputs, where supplementary protection is acceptable.')
        add('error' if supp else 'info', 'UL 508A', 'branch_protection', msg)
    # ================= 8. E3 signal-name collisions =================================================
    for c in g['checks'].get('signal_name_collision', []):
        mem = '; '.join(' + '.join(m[:4]) for m in c['members'])
        di = sum(1 for m in c['members'] if any(re.match(r'(DI\d+|[A-Z]+\d+):Input \d+$', x) and cfg.io_kind(bare(x)[0], D.get(bare(x)[0])) == 'DI' for x in m))
        zero_v = any(any(bare(x)[0] in cfg.DC_COMMONS for x in m) for m in c['members'])
        sev = 'error' if di > 1 else 'review' if zero_v else 'warning'
        why = ('Separate input circuits would be tied together.' if di > 1 else
               f'These are 0 V systems ({", ".join(sorted(cfg.DC_COMMONS))}) that are only joined through earth bonds. Decide whether they are one 0 V system or two, and name them accordingly.' + (' The incoming supply ground also carries this name.' if any(cfg.SUPPLY in x for m in c['members'] for x in m) else '') if zero_v else
               'Two circuits share the name, so a wire list exported from the E3 project would join them. Rename so each circuit has its own signal.')
        add(sev, 'Drawing', 'signal_name_collision', f'E3 signal {c["signal"]} is attached to {len(c["nets"])} circuits that are drawn as separate wires: {mem}. In E3 one signal name is one electrical net, so a wire list, terminal plan or continuity test exported from the E3 project will join them. ' + why, net=c['nets'][0])
    F.sort(key=lambda f: (cfg.SEV[f['severity']], f['category'], f['rule']))
    cfg.dump(dict(panel=panel, findings=F), f'{panel}_review.json')
    return F

if __name__ == '__main__':
    for p in sys.argv[1:] or cfg.PANELS:
        print('=====', p)
        for f in run(p): print(' ', f['severity'].upper(), f['category'], f['rule'], '|', f['message'][:240])
