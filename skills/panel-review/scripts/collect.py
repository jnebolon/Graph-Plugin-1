"""Merge every check output and findings_manual.json into one findings list.

  python collect.py [--job <folder>]

Writes <work>/<panel>_findings.json, <work>/all_findings.json and <deliver>/design_checks.csv.
Each finding: panel, severity, category, rule, basis, message, wire/device/net, status (open).
"""
import sys, os, csv, json, collections
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import cfg

RULE_CAT = {
    'gauge_vs_ocpd': 'Wiring', 'line_side_tap': 'Wiring', 'terminal_wire_range': 'Terminals', 'conductors_per_point': 'Terminals',
    'egc_size': 'Grounding', 'colour_vs_role': 'Wiring', 'dc0v_pe_same_net': 'Grounding', 'dc0v_pe_bond': 'Grounding',
    'ac_dc_mixed': 'Wiring', 'coil_return': 'Logic', 'coil_drive': 'Logic', 'io_shorted_to_supply': 'PLC', 'io_unpowered': 'PLC',
    'io_terminal_only': 'PLC', 'return_smaller_than_supply': 'Wiring', 'duplicate_wire_number': 'Drawing', 'psu_budget': 'Loads',
    'breaker_rating_mismatch': 'Drawing', 'breaker_rating_unknown': 'Drawing',
    'breaker_load': 'Loads', 'contact_rating': 'Loads', 'panel_fla': 'Loads', 'supply_voltage': 'Field interface',
    'coil_voltage': 'Logic', 'do_channel': 'PLC', 'do_module_load': 'PLC', 'ptcb_load': 'Loads', 'actuator_load': 'Loads',
    'psu_load': 'Loads', 'loop_budget': 'Loads'}
BASIS = {'markups': 'markup scan', 'datasheet': 'datasheet load/voltage', 'review': 'design review', 'deep': 'logic and interfaces', 'manual': 'datasheet reading (manual)'}

def norm(f, panel, src):
    f = dict(f)
    f.setdefault('source', src)
    f['category'] = f.get('category') or RULE_CAT.get(f['rule'], 'Wiring')
    f['basis'] = BASIS.get(f['source'], 'drawing rule')
    f['panel'] = panel
    f.setdefault('status', 'open')
    return f

def run():
    allf = []
    man = []
    mf = cfg.job_path(cfg.J.get('manual_findings', 'findings_manual.json'))
    if os.path.exists(mf):
        man = json.load(open(mf, encoding='utf-8')).get('findings', [])
    for p in cfg.PANELS:
        F = []
        for k, src in (('drc', 'drawing'), ('dschecks', 'datasheet'), ('review', 'review'), ('deep', 'deep')):
            fn = cfg.path(f'{p}_{k}.json')
            if os.path.exists(fn): F += [norm(f, p, src) for f in json.load(open(fn, encoding='utf-8'))['findings']]
        if os.path.exists(cfg.path('markups_findings.json')):
            for m in cfg.load('markups_findings.json'):
                ps = m.get('panels', 'all')
                if ps == 'all' or p in ps: F.append(norm({k: v for k, v in m.items() if k != 'panels'}, p, 'markups'))
        for m in man:
            ps = m.get('panels', 'all')
            if ps == 'all' or p in ps: F.append(norm({k: v for k, v in m.items() if k != 'panels'}, p, 'manual'))
        F.sort(key=lambda f: (cfg.SEV[f['severity']], f['category'], f['rule']))
        cfg.dump(F, f'{p}_findings.json'); allf += F
    if os.path.exists(cfg.path('diff_findings.json')):
        allf += [norm(f, 'compare', 'deep') for f in cfg.load('diff_findings.json')]
    allf += [norm({k: v for k, v in m.items() if k != 'panels'}, 'compare', 'manual') for m in man if m.get('panels') == ['compare']]
    cfg.dump(allf, 'all_findings.json')
    with open(os.path.join(cfg.DELIVER, 'design_checks.csv'), 'w', newline='', encoding='utf-8') as fh:
        w = csv.writer(fh); w.writerow(['panel', 'severity', 'category', 'check', 'basis', 'finding', 'wire', 'device', 'net', 'status'])
        for f in sorted(allf, key=lambda f: (cfg.SEV[f['severity']], f['panel'], f['category'], f['rule'])):
            w.writerow([f['panel'], f['severity'], f['category'], f['rule'], f['basis'], f['message'], f.get('wire', ''), f.get('device', ''), f.get('net', ''), f['status']])
    return allf

if __name__ == '__main__':
    A = run()
    c = collections.Counter((f['panel'], f['severity']) for f in A)
    print(len(A), 'findings'); print(dict(sorted(c.items())))
