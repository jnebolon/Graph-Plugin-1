"""Example design check on board graphs: every IC power pin needs a decoupling capacitor.

    python -I example_checks.py <bundle or folder of bundles> [--quiet]

A bundle is a folder with board-graph/builds.json (written by the panel-review plugin, or anything that
follows its board graph format). For the latest PCB build of each board, it writes
board-graph/__plugin__-findings.json: the findings in the shared finding shape, with existing waivers
(board-graph/waivers.csv) applied. builds.json and every other board-graph record are only read.

Replace RULESET, check() and the rule below with your own. Keep each finding's subject stable from one
build to the next: the subject key is what an engineer's waiver names.
"""
import json, os, sys
from datetime import datetime, timezone
from pathlib import Path

HERE = Path(os.path.abspath(__file__)).parent
sys.path.insert(0, str(HERE / 'boardgraph'))
import bgcore  # noqa: E402

PLUGIN = '__plugin__'
RULESET = '__plugin__/1'                       # bump when a rule's meaning changes
OUT_NAME = f'{PLUGIN}-findings.json'


def check(g):
    """Findings for one board graph. Reads only the board-graph core: components, pins, nets."""
    comps = {c['id']: c for c in g['components']}
    nets = {n['id']: n for n in g['nets']}
    pins_on = {}                              # net id -> [pin record]
    for p in g['pins']:
        pins_on.setdefault(p['target'], []).append(p)

    def is_ground(net_id):
        return (nets.get(net_id) or {}).get('net_class') == 'ground'

    # nets that have a fitted capacitor between them and ground
    decoupled = set()
    for c in g['components']:
        if c['element_type'] != 'capacitor' or c.get('dnp'):
            continue
        ends = {p['target'] for p in g['pins'] if p['source'] == c['id']}
        if len(ends) == 2 and any(is_ground(n) for n in ends):
            decoupled |= {n for n in ends if not is_ground(n)}

    out = []
    for p in g['pins']:
        c = comps.get(p['source']) or {}
        if c.get('element_type') != 'ic' or c.get('dnp') or p.get('electrical') != 'Power':
            continue
        if is_ground(p['target']) or p['target'] in decoupled:
            continue
        net = nets[p['target']]['label']
        out.append(bgcore.finding(
            'ic_power_pin_not_decoupled', 'warning',
            f"{c['label']} pin {p['pin']} ({p.get('pin_name') or 'power'}) is on net '{net}', which has no capacitor "
            f"to ground. Add a decoupling capacitor close to the pin, or confirm the datasheet does not need one.",
            f"ref={c['label']};pin={p['pin']}", inputs={'net': net, 'pin': f"{c['label']}.{p['pin']}"},
            ref=c['label'], net=net))
    return out


def run_bundle(bundle):
    builds = bgcore.load_builds(bundle)
    waivers = bgcore.read_waivers(bundle)
    boards = []
    for b in bgcore.latest(builds, domain='pcb'):
        fs = bgcore.apply_waivers(check(b['graph']), waivers)
        boards.append(dict(board=b['graph']['board'], build_id=b['build_id'], build_no=b['build_no'],
                           count=len(fs), waived=sum(f['waived'] for f in fs), findings=fs))
    if not boards:
        return None
    doc = dict(schema='board-findings/1', ruleset=RULESET,
               created_at=datetime.now(timezone.utc).isoformat(timespec='seconds'),
               note=f'Findings from the {PLUGIN} plugin for the latest build of each board. builds.json is not changed.',
               boards=boards)
    (Path(bundle) / 'board-graph' / OUT_NAME).write_text(json.dumps(doc, indent=1, ensure_ascii=False), encoding='utf-8')
    return doc


def main(argv):
    quiet = '--quiet' in argv
    roots = [a for a in argv if not a.startswith('--')]
    if not roots:
        sys.exit(__doc__)
    for r in roots:
        for bundle in bgcore.find_bundles(r):
            doc = run_bundle(bundle)
            if not doc:
                if not quiet:
                    print(f'{bundle.name}: no PCB build, skipped')
                continue
            for bd in doc['boards']:
                print(f"{bd['board']}: build {bd['build_no']}, {bd['count']} findings, {bd['waived']} waived")


if __name__ == '__main__':
    main(sys.argv[1:])
