"""Build and test pack (xlsx) from the corrected panel graph: wire list / continuity test,
I/O checkout, field wiring list, power-up and E-stop test procedure."""
import re, sys, os, json, collections
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import cfg, checks
from checks import bare
from openpyxl import Workbook
from openpyxl.styles import Font, PatternFill, Alignment, Border, Side
from openpyxl.utils import get_column_letter

HDR = PatternFill('solid', fgColor='1F3864'); HF = Font(bold=True, color='FFFFFF'); WR = Alignment(wrap_text=True, vertical='top')
thin = Side(style='thin', color='BFBFBF'); BOX = Border(top=thin, bottom=thin, left=thin, right=thin)

def end_s(e):
    d = e.get('device') or '?'; f = f"[{e['func']}]" if e.get('func') else ''
    return f"{d}{f}:{e.get('pin') or '?'}"

def sheet(wb, title, cols, rows, widths):
    ws = wb.create_sheet(title[:31])
    ws.append(cols)
    for c in ws[1]: c.fill = HDR; c.font = HF; c.alignment = WR; c.border = BOX
    for r in rows:
        ws.append(r)
    for row in ws.iter_rows(min_row=2):
        for c in row: c.alignment = WR; c.border = BOX
    for i, w in enumerate(widths, 1): ws.column_dimensions[get_column_letter(i)].width = w
    ws.freeze_panes = 'A2'; ws.auto_filter.ref = ws.dimensions
    return ws

def build(panel, wb):
    checks.run(panel); C = checks.CTX; g = C['g']; D = C['D']; N = C['nets']; no = C['nets_of']
    P = panel[:3].upper() + ' ' if len(cfg.PANELS) > 1 else ''
    io = lambda t: dict(cfg.part((D.get(t, {}).get('pn') or [''])[0]), io=cfg.io_kind(t, D.get(t)))
    lab = {}
    for w in g['wires']:
        for e in w['ends']:
            if e.get('channel_label'): lab[(e['device'], e['pin'])] = e['channel_label']
    roles = C['roles']
    # ---- 1. wire list + continuity -------------------------------------------------------------
    rows = []
    for w in sorted(g['wires'], key=lambda w: (int(w['number']) if str(w['number']).isdigit() else 99999, w['number'])):
        a, b = (w['ends'] + [{}, {}])[:2]
        n = N.get(w['net'], {})
        rows.append([w['number'], w['gauge'], w['color'], 'field' if w['field'] else 'panel', end_s(a), f"{a.get('sheet')}/{a.get('zone')}", end_s(b), f"{b.get('sheet')}/{b.get('zone')}",
                     ' '.join(n.get('signals', [])) or n.get('name', ''), roles.get(w['net']) or '', '', ''])
    sheet(wb, f'{P}wire list', ['Wire', 'AWG', 'Colour', 'Panel/field', 'From', 'Sheet/zone', 'To', 'Sheet/zone', 'Signal', 'Net role', 'Continuity OK (✓)', 'Checked by / date'],
          rows, [7, 6, 12, 9, 26, 9, 26, 9, 12, 12, 12, 16])
    # nets: one row per net, points listed; isolation pairs for adjacent PLC channels
    rows = []
    for n in sorted(N.values(), key=lambda n: n['id']):
        pts = sorted(p for p in n['pins'])
        if len(pts) < 2: continue
        rows.append([n['id'], ' '.join(n['signals']) or n['name'], roles.get(n['id']) or '', len(pts), ' | '.join(pts), ', '.join(n['wires']), ''])
    sheet(wb, f'{P}continuity by net', ['Net', 'Signal', 'Role', 'Points', 'All points that must ring together', 'Wires', 'OK (✓)'], rows, [8, 10, 11, 7, 90, 30, 8])
    # ---- 2. I/O checkout ---------------------------------------------------------------------------
    def path(t, pin):
        seen, st, terms, far = set(), list(no(t, pin)), [], set()
        while st:
            n = st.pop()
            if n in seen: continue
            seen.add(n)
            for x in N[n]['pins']:
                d_ = bare(x)[0]
                if d_ == t: continue
                if D.get(d_, {}).get('category') == 'terminal_strip':
                    terms.append(x)
                    for b, how in C['dom_passes'].get(n, ()):
                        if how == d_: st.append(b)
                    continue
                far.add(x)
        return sorted(set(terms)), sorted(far)
    rows = []
    for m in sorted((t for t, d in D.items() if d['category'] == 'plc_io_module'), key=cfg.num):
        p_ = (D[m].get('pn') or [''])[0]; pp = io(m); kind_ = pp.get('io', '')
        n_ch = pp.get('channels', 16 if kind_ in ('DI', 'DO') else 8)
        for i in range(n_ch):
            ch = ('Input ' if kind_ in ('DI', 'AI') else 'Output ') + str(i) + ('' if kind_ in ('DI', 'DO') else '+')
            L = lab.get((m, ch), '')
            terms, far = path(m, ch)
            fdev = [x for x in far if D.get(bare(x)[0], {}).get('category') != 'plc_io_module']
            if kind_ == 'DI':
                typ = 'DC input' + (f' ({pp["input_ma"]} mA)' if pp.get('input_ma') else ''); test = 'Operate the field contact (or jumper its terminal to the input supply) → input LED and PLC tag ON; release → OFF.'
            elif kind_ == 'DO':
                rel = [x.split(':')[0] for x in fdev if x.endswith(':A1')]
                typ = 'DC output' + (' → relay coil' if rel else '')
                test = f'Force ON → {", ".join(rel) or "load"} picks up (LED); check the field device it switches; force OFF → drops out.' if rel else 'Force ON → measure the output voltage at the terminal.'
            elif kind_ == 'AI':
                two = any(cfg.part(next((x_["part"] for x_ in cfg.J.get('tag_loads', []) if re.match(x_['pattern'], bare(x)[0]) and x_.get('part')), '')).get('loop', {}).get('wires') == 2 for x in fdev)
                typ = '4-20 mA, ' + ('2-wire loop-powered transmitter' if two else 'active transmitter' if fdev else 'spare')
                test = 'Inject 4, 12, 20 mA with a loop calibrator (or simulate at the transmitter) → PLC reads 0 / 50 / 100 % of range; check scaling.' if fdev else ''
            else:
                typ = 'analog output'; test = 'Force 4, 12, 20 mA → measure at the field terminals / device display.' if fdev else ''
            spare = not fdev
            rows.append([m, p_, ch, L or ('SPARE' if spare else ''), ', '.join(terms), ', '.join(fdev), typ, '' if spare else test, '', ''])
    sheet(wb, f'{P}IO checkout', ['Module', 'Catalog', 'Channel', 'Label', 'Panel terminals', 'Field device / relay', 'Signal type', 'Test', 'Result', 'By / date'],
          rows, [7, 11, 10, 22, 20, 30, 24, 50, 10, 14])
    # ---- 3. field wiring list ---------------------------------------------------------------------
    rows = []
    shields = {}
    for t, d in D.items():
        if re.match(r'^SH\d', t):
            for pin in d['pins']:
                for n in no(t, pin): shields[t] = ', '.join(x for x in N[n]['pins'] if not x.startswith('SH'))
    for w in sorted(g['wires'], key=lambda w: (int(w['number']) if str(w['number']).isdigit() else 99999)):
        if not w['field']: continue
        ends = w['ends']
        isf = lambda e: D.get(e.get('device'), {}).get('category') == 'field_device' or (e.get('device') or '') == cfg.SUPPLY or re.match(r'^SH\d', e.get('device') or '')
        term = [e for e in ends if not isf(e)]
        dev = [e for e in ends if isf(e)]
        rows.append([w['number'], end_s(term[0]) if term else end_s(ends[0]), end_s(dev[0]) if dev else end_s(ends[-1]), w['gauge'], w['color'],
                     ' '.join(N.get(w['net'], {}).get('signals', [])), f"{(dev or ends)[0].get('sheet')}/{(dev or ends)[0].get('zone')}", ''])
    sheet(wb, f'{P}field wiring', ['Wire', 'Panel terminal', 'Field device:pin', 'AWG', 'Colour', 'Signal', 'Sheet/zone', 'Installed / rung (✓)'], rows, [7, 16, 30, 6, 12, 10, 10, 14])
    if shields:
        ws = wb[f'{P}field wiring']; ws.append([]); ws.append(['Cable shields: drain to panel GND only, cut back and insulate at the field end'])
        for k, v in sorted(shields.items()): ws.append([k, v])
    # ---- 4. power-up and E-stop procedure (generic; add job steps in job.json "powerup_extra") ----
    k, kb = cfg.role(panel, 'safety_relay'), cfg.role(panel, 'bus_relay')
    rt = C['rating']
    ac = [b for b in sorted(rt, key=cfg.num) if any(n in C['ac_dom'] for n in no(b, '2'))]
    dc = [b for b in sorted(rt, key=cfg.num) if b not in ac]
    psus = sorted((t for t, d in D.items() if d['category'] == 'power_supply'), key=cfg.num)
    adj = [b for b in dc if cfg.part((D[b].get('pn') or [''])[0]).get('adjustable')]
    do_mods = sorted((t for t in D if io(t).get('io') == 'DO'), key=cfg.num)
    F = cfg.load(f'{panel}_findings.json') if os.path.exists(cfg.path(f'{panel}_findings.json')) else []
    gotcha = {f['rule']: f['message'] for f in F}
    pe = '/'.join(sorted(cfg.PE_BARS)) or 'PE bar'
    steps = [
        ('A. Before power', f'All breakers OFF, {cfg.DISCONNECT} OFF' + (', E-stop pressed' if k else '') + '. Remove PLC terminal blocks if required by your shop practice.', 'Visual'),
        ('A. Before power', f'PE continuity: {pe} to enclosure body, door, back panel(s), each DIN rail and every device PE terminal (< 0.1 Ω).', 'Ohmmeter'),
        ('A. Before power', 'Insulation resistance 500 V DC, line and neutral to PE, with surge protectors, power supplies and electronics disconnected (> 1 MΩ).', 'Megger'),
        ('A. Before power', 'Point-to-point continuity: every wire on the wire-list sheet; record ✓.', 'Ohmmeter'),
    ]
    if k: steps.append(('A. Before power', f'Confirm and record the {k} configuration switch setting (channels, cross-circuit detection, start mode) against the drawing.', 'Visual'))
    if adj: steps.append(('A. Before power', 'Set adjustable electronic breakers to the drawn currents: ' + ', '.join(f'{b} {rt[b]:g} A' for b in adj) + '.', 'Visual'))
    steps += [
        ('B. AC', f'Close {cfg.DISCONNECT}. Measure line-neutral and neutral-PE at the line side of {cfg.MAIN_BREAKER or "the main breaker"}.', 'DMM'),
        ('B. AC', 'Close the AC breakers one at a time: ' + ', '.join(ac) + f'. Power supplies {", ".join(psus)} start; DC OK LEDs on.', 'DMM'),
    ]
    if kb: steps.append(('B. AC', f'With the E-stop still pressed, {kb} must stay OFF and the loads it switches must read 0 V.', 'DMM'))
    steps += [
        ('C. 24 VDC', f'Measure {", ".join(psus)} output; set to 24.0-24.5 V.', 'DMM'),
        ('C. 24 VDC', 'Switch on the DC breakers one at a time; check the status LED and voltage at the fed strip. Order: ' + ', '.join(dc) + '.', 'DMM'),
        ('C. 24 VDC', 'PLC, HMI and network devices boot; PLC sees all modules with no faults (output modules fed through the safety relay show field-power loss until the E-stop is reset).', 'PLC'),
    ]
    if k:
        steps += [
            ('D. E-stop', f'Release the E-stop, press reset: {k} energises' + (f', {kb} picks up' if kb else '') + ', safety-fed output modules get field power.', 'DMM'),
            ('D. E-stop', 'Expected on reset (finding restart_on_reset): ' + gotcha.get('restart_on_reset', 'nothing restarts without a separate start command.')[:300], 'Observe'),
            ('D. E-stop', f'Force each output ON. Press the E-stop: {k} drops' + (f', {kb} drops' if kb else '') + ', safety-fed outputs drop, actuators go to their de-energised position.', 'Observe'),
            ('D. E-stop', 'Expected (finding estop_not_covering): ' + gotcha.get('estop_not_covering', 'all actuator relays drop.')[:300], 'Observe'),
            ('D. E-stop', 'Cross-circuit test: with the E-stop released, short channel 1 to channel 2 at the terminals: the safety relay must trip and not reset until the short is removed.', 'Observe'),
            ('D. E-stop', 'Reset with the reset button held in: the safety relay must NOT start until the button is released (monitored start).', 'Observe'),
        ]
    steps += [
        ('E. Functional', 'I/O checkout sheet: every channel, with field devices connected or simulated.', 'PLC'),
        ('E. Functional', 'Analog loops: 4 / 12 / 20 mA at each channel; confirm 2-wire loops read correctly at the set supply voltage.', 'Calibrator'),
        ('E. Functional', 'Valves and actuators: command each position; confirm the position inputs match the actual position.', 'Observe'),
    ]
    steps += [tuple(x) for x in cfg.J.get('powerup_extra', [])]
    sheet(wb, f'{P}power-up + E-stop', ['Stage', 'Step', 'Tool', 'Result / reading', 'By / date'], [list(s[:2]) + [s[2], '', ''] for s in steps], [14, 110, 11, 22, 14])

if __name__ == '__main__':
    if not cfg.PANELS:                       # boards get a graph only; the build/test pack is for panels
        print('build/test pack: no panels in job.json, skipped'); sys.exit(0)
    wb = Workbook(); wb.remove(wb.active)
    for p in cfg.PANELS: build(p, wb)
    out = os.path.join(cfg.DELIVER, 'build_test_pack.xlsx')
    wb.save(out); print(out, wb.sheetnames)
