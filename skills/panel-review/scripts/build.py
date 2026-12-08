"""Assemble per-page extractions into a panel graph (devices, pins, wires, jumpers, cables, nets)."""
import re, json, collections, sys
sys.path.insert(0, __import__('os').path.dirname(__file__))
from extract import UF

CATEGORY = [
    (r'^PLC\d+$', 'plc_controller'), (r'^(DI|DO|AI|AO)\d+$', 'plc_io_module'), (r'^CB\d+$', 'circuit_breaker'),
    (r'^K\d+$', 'relay'), (r'^PS\d+$', 'power_supply'), (r'^X\d+$', 'terminal_strip'), (r'^E\d+$', 'distribution_block'),
    (r'^F\d+$', 'fuse'), (r'^SPD\d+$', 'surge_protector'), (r'^DIS\d+$', 'disconnect'), (r'^SW\d+$', 'ethernet_switch'),
    (r'^ETH\d+$', 'router'), (r'^HMI\d+$', 'hmi'), (r'^PB\d+$', 'pushbutton'), (r'^AC\d+$', 'enclosure_ac'),
    (r'^A\d+$', 'module'), (r'^ENC\d+$', 'enclosure'), (r'^C\d+$', 'cable'),
    (r'^[A-Z]{1,4}-\d', 'field_device'),
]

EXTRA_CATEGORY = []   # set from job.json 'categories' by graph_build.py

def category(tag):
    for rx, c in EXTRA_CATEGORY + CATEGORY:
        if re.match(rx, tag or ''): return c
    return 'other'


def build(panel, pages, bom, sheet_titles):
    uf = UF()
    gid = lambda p, n: f'{p}/{n}'
    pin_at = {}            # gid -> pin dict (with page)
    ident_nodes = collections.defaultdict(list)
    for r in pages:
        p = r['page']
        for n in r['node_comp']:
            uf.f(gid(p, n))
        for a, b, typ, dashed in r['edges']:
            uf.u(gid(p, a), gid(p, b))
        anchor_nodes = collections.defaultdict(list)
        for n, pin in r['pins'].items():
            pin = dict(pin, page=p, node=gid(p, n))
            pin_at[gid(p, n)] = pin
            if pin['kind'] == 'terminal' and pin.get('anchor'):
                anchor_nodes[tuple(pin['anchor'])].append(gid(p, n))
            if pin['kind'] in ('terminal', 'device', 'block') and pin.get('device') and pin.get('pin'):
                ident_nodes[(pin['device'], pin['pin'])].append(gid(p, n))
        for k, ns in anchor_nodes.items():
            for x in ns[1:]: uf.u(ns[0], x)
    # same device:pin identity anywhere -> same net
    # (same label drawn twice on one sheet at different spots = distinct physical pins, e.g. PS1 '-' twice)
    dup_pins = []
    for k, ns in ident_nodes.items():
        by_page = collections.defaultdict(list)
        for x in ns: by_page[pin_at[x]['page']].append(x)
        reps = []
        for p_, xs in by_page.items():
            pos = {tuple(pin_at[x].get('anchor') or pin_at[x]['xy']) for x in xs}
            if len(pos) > 1 and not all(pin_at[x]['kind'] == 'terminal' for x in xs):
                far = max(abs(a[0]-b_[0]) + abs(a[1]-b_[1]) for a in pos for b_ in pos)
                if far > 14:
                    dup_pins.append(dict(device=k[0], pin=k[1], sheet=p_, positions=len(pos)))
                    continue
            for x in xs[1:]: uf.u(xs[0], x)
            reps.append(xs[0])
        for x in reps[1:]: uf.u(reps[0], x)
    # off-page pairing
    offp = [pin for pin in pin_at.values() if pin['kind'] == 'offpage']
    by_page_zone = collections.defaultdict(list)
    for pin in offp: by_page_zone[(pin['page'], pin['zone'])].append(pin)
    unpaired = []
    by_page_zone = collections.defaultdict(list)
    for pin in offp: by_page_zone[(pin['page'], pin.get('hex_zone') or pin['zone'])].append(pin)
    COLS = 'ABCDEFGHIJKLMNOPQR'
    def neighbours(z):
        m = re.match(r'(\d+)([A-R])', z); r, c = int(m.group(1)), COLS.index(m.group(2))
        return [f'{r + dr}{COLS[c + dc]}' for dr in (0, -1, 1) for dc in (0, -1, 1) if 0 <= c + dc < 18]
    ident_prefix = collections.defaultdict(list)
    for (dev, pn), ns in ident_nodes.items():
        ident_prefix[dev].append((pn, ns))
    alt_nodes = collections.defaultdict(list)
    for g, pin in pin_at.items():
        for a_ in pin.get('alt') or ():
            if pin.get('device'): alt_nodes[(pin['device'], a_)].append(g)
    def lookup_ident(remote):
        dev, _, pn = remote.partition(':')
        if (dev, pn) in ident_nodes: return ident_nodes[(dev, pn)]
        if (dev, pn) in alt_nodes: return alt_nodes[(dev, pn)]
        for p2, ns in ident_prefix.get(dev, []):          # '1DC+' vs drawn '1DC+J' etc.
            if p2.rstrip('J') == pn.rstrip('J') or p2.replace(' ', '') == pn: return ns
        return None
    for pin in offp:
        m = re.match(r'^(\d+)\.(\d+[A-R])$', pin['xref'] or '')
        ok = False
        if m and pin.get('remote'):
            # the remote label ('X4:3T') names the far-end pin exactly; prefer it to zone matching
            q = int(m.group(1))
            ns = [n_ for n_ in (lookup_ident(pin['remote']) or []) if pin_at.get(n_, {}).get('page') == q]
            if ns:
                uf.u(pin['node'], ns[0]); ok = True
        if m and not ok:
            q, z = int(m.group(1)), m.group(2)
            myz = pin.get('hex_zone') or pin['zone']
            best = None
            for rank, zz in enumerate(neighbours(z)):
                for c in by_page_zone.get((q, zz), []):
                    if c is pin or not (c['xref'] or '').startswith(f"{pin['page']}."): continue
                    cz = c['xref'].split('.', 1)[1]
                    mutual = 0 if cz == myz else (1 if cz in neighbours(myz) else 3)
                    sigpen = 0 if (not pin.get('sig') or not c.get('sig') or pin['sig'] == c['sig']) else 5
                    score = mutual + (0 if rank == 0 else 1) + sigpen
                    if best is None or score < best[0]: best = (score, c)
            if best and best[0] <= 3:
                uf.u(pin['node'], best[1]['node']); ok = True
        if not ok and pin.get('remote'):
            ns = lookup_ident(pin['remote'])
            if ns: uf.u(pin['node'], ns[0]); ok = True
        if not ok: unpaired.append(pin)
    # same wire number on several pages -> same wire
    wire_nodes = collections.defaultdict(list)
    for r in pages:
        for w in r['wires']:
            for e in w['ends']: wire_nodes[w['number']].append(gid(r['page'], e))
    for num, ns in wire_nodes.items():
        for x in ns[1:]: uf.u(ns[0], x)
    # signals
    sig_nodes = collections.defaultdict(list)
    for r in pages:
        for s, c in r['sig_on']: sig_nodes[s].append(gid(r['page'], c))
    for pin in offp:
        if pin.get('sig'): sig_nodes[pin['sig']].append(pin['node'])
    # E3 signal names normally mark one net, but this drawing set reuses names for separate
    # circuits (e.g. #210 on five DI wires). Nets are built from drawn connections only; a
    # signal name that spans several physical nets is reported as a collision.
    import os
    sig_collisions = []
    if os.environ.get('SIGNAL_UNION') == '1':
        for s, ns in sig_nodes.items():
            for x in ns[1:]: uf.u(ns[0], x)

    # ---------------- untagged symbols: infer name from PLC channel label on same net -----------
    def chan_tag(label):
        m = re.match(r'^([A-Z]{1,4}[- ]\d{2,3}[A-Z]?)', label or '')
        return m.group(1).replace(' ', '-') if m else None
    root_chan = collections.defaultdict(set)
    for g, pin in pin_at.items():
        if pin.get('channel_label'): root_chan[uf.f(g)].add(pin['channel_label'])
    groups = collections.defaultdict(list)
    for g, pin in pin_at.items():
        if pin['kind'] == 'device' and not pin.get('device') and pin.get('box'):
            groups[(pin['page'], tuple(pin['box']))].append(pin)
    # merge nearby untagged symbol parts (connector stubs + body drawn as separate clusters)
    keys = list(groups); gu2 = UF()
    for k in keys: gu2.f(k)
    for i, a in enumerate(keys):
        for c in keys[i + 1:]:
            if a[0] != c[0]: continue
            A, C = a[1], c[1]
            if A[0] - 60 <= C[2] and C[0] - 60 <= A[2] and A[1] - 4 <= C[3] and C[1] - 4 <= A[3]:
                gu2.u(a, c)
    merged = collections.defaultdict(list)
    for k in keys: merged[gu2.f(k)].extend(groups[k])
    groups = merged
    inferred = []
    for k, ps in groups.items():
        labels = set(); tags_ = set()
        for pin in ps:
            ls = root_chan.get(uf.f(pin['node']), set())
            ts = {chan_tag(l) for l in ls} - {None}
            if len(ts) == 1:                      # a net that leads to exactly one labelled PLC channel
                tags_ |= ts; labels |= ls
        if len(tags_) == 1:
            t = tags_.pop()
            for pin in ps:
                pin['device'] = t; pin['inferred'] = 'device tag inferred from PLC channel label ' + '/'.join(sorted(labels))
            inferred.append(dict(sheet=k[0], device=t, via=sorted(labels)))
    # ---------------- synthetic pin names for unlabeled symbol pins ------------------------
    # Numbered per device+function across the whole drawing, so no two physical terminals share a
    # name: a contact's two terminals are often detected as two separate boxes, and the same device
    # can be drawn as several contacts; per-box numbering named every one of them 'p1'.
    sgroups = collections.defaultdict(list)
    for g, pin in pin_at.items():
        if pin['kind'] == 'device' and pin.get('device') and not pin.get('pin'):
            sgroups[(pin['device'], pin.get('func'))].append(pin)
    for k, ps in sgroups.items():
        for i, pin in enumerate(sorted(ps, key=lambda p: (p['page'], round(p['xy'][1] / 7.2), p['xy'][0], p['xy'][1]))):
            pin['pin'] = f'p{i+1}'; pin['synthetic'] = True

    # ---------------- nets -----------------------------------------------------------
    def pin_label(pin):
        if pin['kind'] == 'offpage': return None
        d = pin.get('device') or '?'
        f = pin.get('func')
        p = pin.get('pin') or '?'
        return f"{d}{('['+f+']') if f else ''}:{p}"
    nets = collections.defaultdict(lambda: dict(pins=set(), wires=set(), signals=set(), sheets=set()))
    for g, pin in pin_at.items():
        lab = pin_label(pin)
        if lab: nets[uf.f(g)]['pins'].add(lab)
        nets[uf.f(g)]['sheets'].add(pin['page'])
    for num, ns in wire_nodes.items(): nets[uf.f(ns[0])]['wires'].add(num)
    for s, ns in sig_nodes.items(): nets[uf.f(ns[0])]['signals'].add(s)
    net_ids = {}
    netlist = []
    for i, (root, n) in enumerate(sorted(nets.items(), key=lambda kv: (-len(kv[1]['pins']), sorted(kv[1]['pins'])))):
        if not n['pins'] and not n['wires']: continue
        nid = f'N{len(netlist)+1:04d}'
        net_ids[root] = nid
        name = sorted(n['signals'])[0] if n['signals'] else (f"W{sorted(n['wires'], key=lambda w: int(w))[0]}" if n['wires'] else nid)
        netlist.append(dict(id=nid, name=name, signals=sorted(n['signals']), wires=sorted(n['wires'], key=int),
                            pins=sorted(n['pins']), sheets=sorted(n['sheets'])))

    # ---------------- wires ----------------------------------------------------------
    wires = {}
    for r in pages:
        p = r['page']
        for w in r['wires']:
            W = wires.setdefault(w['number'], dict(number=w['number'], gauge=None, color=None, field=False,
                                                    ends=[], sheets=[], zones=[]))
            W['gauge'] = W['gauge'] or (w['gauge'] or '').replace('AWG ', '') or None
            W['color'] = W['color'] or w['color']
            W['field'] = W['field'] or w['field']
            W['sheets'].append(p); W['zones'].append(f"{p}/{w['zone']}")
            for e in w['ends']:
                pin = pin_at.get(gid(p, e))
                if pin is None:
                    W['ends'].append(dict(kind='junction', net=net_ids.get(uf.f(gid(p, e)))))
                elif pin['kind'] == 'offpage':
                    continue
                else:
                    e_ = dict(kind=pin['kind'], device=pin.get('device'), func=pin.get('func'),
                              pin=pin.get('pin'), sheet=p, zone=pin['zone'])
                    if pin.get('channel_label'): e_['channel_label'] = pin['channel_label']
                    if pin.get('synthetic'): e_['pin_synthetic'] = True
                    if pin.get('inferred'): e_['inferred'] = pin['inferred']
                    W['ends'].append(e_)
    for W in wires.values():
        W['net'] = net_ids.get(uf.f(wire_nodes[W['number']][0]))
        # dedupe identical ends
        seen = set(); ends = []
        for e in W['ends']:
            k = json.dumps({k: v for k, v in e.items() if k not in ('sheet', 'zone')}, sort_keys=True)
            if k in seen: continue
            seen.add(k); ends.append(e)
        W['ends'] = ends

    # ---------------- jumpers (bridges) -------------------------------------------------
    jumpers = []
    for r in pages:
        p = r['page']
        bu = UF()
        bnodes = set()
        for a, b, typ, d in r['edges']:
            if typ == 'bridge': bu.u(a, b); bnodes |= {a, b}
        groups = collections.defaultdict(set)
        for n in bnodes:
            pin = r['pins'].get(n)
            if pin and pin['kind'] != 'offpage':
                groups[bu.f(n)].add(pin_label(dict(pin, page=p)))
            # wires ending on bridge without pin are captured by net
        for g, labs in groups.items():
            labs.discard(None)
            if len(labs) >= 2:
                jumpers.append(dict(sheet=p, members=sorted(labs), net=net_ids.get(uf.f(gid(p, g)))))

    # ---------------- cables -----------------------------------------------------------
    cables = []
    for r in pages:
        p = r['page']
        for c in r.get('cables', []):
            ends = []
            for e in c['ends']:
                pin = r['pins'].get(e)
                if pin: ends.append(dict(device=pin.get('device'), func=pin.get('func'), port=pin.get('pin')))
            cables.append(dict(id=c['id'], pn=c['pn'], field=c['field'], sheet=p, zone=c['zone'], ends=ends))

    # ---------------- devices ---------------------------------------------------------
    bom_by_des = {}
    for row in bom:
        for d in row['designations']:
            bom_by_des.setdefault(d, []).append(row)
    devices = {}
    for g, pin in pin_at.items():
        if pin['kind'] == 'offpage': continue
        t = pin.get('device')
        if not t: continue
        D = devices.setdefault(t, dict(tag=t, category=category(t), pins=set(), functions=set(), sheets=set()))
        if pin.get('pin'): D['pins'].add(pin['pin'])
        if pin.get('alt') and pin.get('pin'): D.setdefault('pin_aliases', {}).setdefault(pin['pin'], set()).update(pin['alt'])
        if pin.get('func'): D['functions'].add(pin['func'])
        if pin.get('captioned') and D['category'] == 'other':
            D['category'] = 'field_device'     # untagged contact named only by its caption ('ATS FAULT')
        D['sheets'].add(pin['page'])
    for c in cables:
        if c['id']:
            devices.setdefault(c['id'], dict(tag=c['id'], category='cable', pins=set(), functions=set(), sheets=set()))['sheets'].add(c['sheet'])
    for t, D in devices.items():
        rows = bom_by_des.get(t, [])
        D['bom'] = [dict(pos=r['pos'], pn=r['pn'], qty=r['qty'], supplier=r['sup'], description=r['desc']) for r in rows]
        D['pn'] = [r['pn'] for r in rows]
        D['in_bom'] = bool(rows)
        D['pin_aliases'] = {k: sorted(v) for k, v in D.get('pin_aliases', {}).items()}
        D['pins'] = sorted(D['pins'], key=lambda s: (len(s), s)); D['functions'] = sorted(D['functions']); D['sheets'] = sorted(D['sheets'])
    bom_only = sorted(d for d in bom_by_des if d not in devices)

    # ---------------- issues ----------------------------------------------------------
    issues = []
    for pin in unpaired:
        issues.append(dict(type='offpage_unpaired', sheet=pin['page'], zone=pin['zone'], xref=pin['xref'], remote=pin.get('remote')))
    for g, pin in pin_at.items():
        if pin['kind'] in ('device', 'terminal', 'block') and (not pin.get('device') or not pin.get('pin')) and not pin.get('synthetic'):
            issues.append(dict(type='pin_unresolved', sheet=pin['page'], zone=pin['zone'], device=pin.get('device'), pin=pin.get('pin')))
    for W in wires.values():
        real = [e for e in W['ends'] if e['kind'] != 'junction']
        if len(real) < 2 and not any(e['kind'] == 'junction' for e in W['ends']):
            issues.append(dict(type='wire_dangling', wire=W['number'], ends=W['ends']))
    # ---------------- consistency checks ---------------------------------------------------
    checks = collections.defaultdict(list)
    net_by_root = {}
    for root, nid in net_ids.items(): net_by_root[root] = nid
    net_pins = {n['id']: set(n['pins']) for n in netlist}
    def norm(p): return re.sub(r'\[.*?\]', '', p)
    net_alts = collections.defaultdict(set)
    for g, pin in pin_at.items():
        for a_ in pin.get('alt') or ():
            net_alts[net_ids.get(uf.f(g))].add(f"{pin.get('device')}:{a_}")
    for pin in offp:
        if not pin.get('remote'): continue
        nid = net_ids.get(uf.f(pin['node']))
        members = {norm(p) for p in net_pins.get(nid, ())} | net_alts.get(nid, set())
        dev, _, pn = pin['remote'].partition(':')
        ok = any(m == f'{dev}:{pn}' or (m.startswith(dev + ':') and m.split(':', 1)[1].rstrip('J') == pn.rstrip('J')) for m in members)
        note = None
        if not ok and re.fullmatch(r'\d\.\d', pn) and any(m.startswith(f'{dev}:{pn[0]}.') for m in members):
            ok = True; note = f'pin {pn} is internally bridged with {pn[0]}.x on the same device (e.g. PTCB double input terminal)'
        checks['xref_label'].append(dict(sheet=pin['page'], zone=pin['zone'], remote=pin['remote'], net=nid, ok=ok, note=note))
    for d_ in dup_pins: checks['duplicate_pin_label'].append(d_)
    for n in netlist:
        outs = sorted(p for p in n['pins'] if re.match(r'^CB\d+:(2|2\.1|2\.2)$', p))
        if len(outs) > 1:
            checks['net_fed_by_multiple_breakers'].append(dict(net=n['id'], signals=n['signals'], breaker_outputs=outs,
                note='two protective devices feed one potential; either intentional paralleling or a signal-name collision in the drawing'))
    checks['signal_name_collision'] = []
    for s_, ns in sig_nodes.items():
        ids = sorted({net_ids.get(uf.f(x)) for x in ns} - {None})
        if len(ids) > 1:
            nl = {n['id']: n for n in netlist}
            checks['signal_name_collision'].append(dict(signal=s_, nets=ids, members=[sorted(nl[i]['pins'])[:10] for i in ids],
                note='one E3 signal name is used on circuits with no drawn connection between them; a wire list or test generated by signal name would join them'))
    for n in netlist:
        if len(n['signals']) > 1:
            checks['net_multiple_signals'].append(dict(net=n['id'], signals=n['signals'], pins=n['pins'][:12]))
    # PLC channel label vs field device actually wired on that channel's net
    field_re = re.compile(r'^[A-Z]{1,4}-\d')
    for g, pin in pin_at.items():
        lab = pin.get('channel_label')
        if not lab: continue
        t = chan_tag(lab)
        if not t: continue
        nid = net_ids.get(uf.f(g))
        devs = {norm(p).split(':')[0] for p in net_pins.get(nid, ())}
        fdevs = sorted(d for d in devs if field_re.match(d))
        if fdevs and t not in fdevs:
            checks['channel_label_mismatch'].append(dict(module=pin['device'], pin=pin['pin'], label=lab, sheet=pin['page'],
                                                          wired_field_devices=fdevs))
    return dict(panel=panel, schema='panel-graph/0', checks=checks, sheets=sheet_titles, devices=devices,
                wires=sorted(wires.values(), key=lambda w: int(w['number'])), jumpers=jumpers, cables=cables,
                nets=netlist, bom_designations_not_drawn=bom_only, inferred_devices=inferred, issues=issues)
