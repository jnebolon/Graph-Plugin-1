"""Optional regression on real boards kept on your own computer. Skipped unless PANEL_REVIEW_BUNDLES
names a folder of PCB bundles (folders with board-graph/builds.json, searched three levels down).

    PANEL_REVIEW_BUNDLES="<folder of bundles>" python -m unittest tests.test_local_bundles -v

Nothing is written into that folder: each bundle is copied to a temp folder first.
For each PCB bundle:
  - findings: pcb_checks.py on a copy gives the same findings (board, rule, subject, severity, status)
    as the bundle's own board-graph/findings.json, when that is for the latest build;
  - rebuild: rebuilding from the bundle's files gives the same parts, net membership and cross-checks
    as the newest build pcb_graph.py wrote (the latest in builds.json, or a newer plugin_build.json).
A difference fails with the bundle's name and what changed. Real board data stays on your computer:
never copy it, or this output, into the repo or a pull request.
"""
import os, shutil, tempfile, unittest
from pathlib import Path

from helpers import load

import bgcore
import pcb_checks

ROOT = os.environ.get('PANEL_REVIEW_BUNDLES')
HEAVY = {'_panel-review', 'datasheets', 'specs', 'where-used', '_board-viewer', '_bundles', '.git'}
PLUGIN_BUILDER = 'panel-review pcb_graph/1'


def bundles():
    return [b for b in pcb_checks.bundles_in(ROOT)] if ROOT else []


def pcb_latest(bundle):
    try:
        return pcb_checks.latest(load(Path(bundle) / 'board-graph' / 'builds.json'))
    except (ValueError, KeyError):
        return []


def baseline(bundle):
    """The newest build pcb_graph.py wrote for this bundle: its latest build in builds.json, or the newer
    board-graph/plugin_build.json (a rebuild written for comparison, not yet added to builds.json)."""
    cands = [x for x in pcb_latest(bundle) if ((x.get('sources') or {}).get('versions') or {}).get('builder') == PLUGIN_BUILDER]
    pb = Path(bundle) / 'board-graph' / 'plugin_build.json'
    if pb.exists():
        cands += [x for x in load(pb) if ((x.get('sources') or {}).get('versions') or {}).get('builder') == PLUGIN_BUILDER]
    if len({x['graph']['board'] for x in cands}) > 1:
        return None
    return max(cands, key=lambda x: x.get('created_at') or '') if cands else None


def finding_keys(board_doc):
    return sorted((board_doc['board'], f['rule'], f.get('subject_key') or '', f['severity'], f['status'])
                  for f in board_doc['findings'])


def members(g):
    d = {}
    for p in g['pins']:
        d.setdefault(p['target'], set()).add(f"{p['source']}.{p['pin']}")
    return {frozenset(v) for v in d.values()}


@unittest.skipUnless(ROOT, 'set PANEL_REVIEW_BUNDLES to a folder of PCB bundles to run these')
class LocalBundles(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix='panel-review-local-'))

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_findings_unchanged(self):
        n = 0
        for b in bundles():
            fp = b / 'board-graph' / 'findings.json'
            latest = pcb_latest(b)
            if not fp.exists() or not latest:
                continue
            old = {x['build_id']: x for x in load(fp).get('boards', [])}
            if any(x['build_id'] not in old for x in latest):
                continue                                   # findings.json is for an older build
            with self.subTest(bundle=b.name):
                dst = self.tmp / b.name
                shutil.copytree(b / 'board-graph', dst / 'board-graph')
                new = pcb_checks.run_bundle(dst)
                for bd in new['boards']:
                    self.assertEqual(finding_keys(bd), finding_keys(old[bd['build_id']]), f'{b.name}: findings changed')
                n += 1
        if not n:
            self.skipTest('no bundle with findings.json for its latest build')

    def test_rebuild_unchanged(self):
        import pcb_graph
        n = 0
        for b in bundles():
            base = baseline(b)
            if not base or not (b / 'job.json').exists():
                continue
            with self.subTest(bundle=b.name):
                boards = list((load(b / 'job.json').get('boards') or {}))
                board = None if len(boards) == 1 else base['graph']['board']
                if board is not None and board not in boards:
                    self.skipTest(f'{b.name}: cannot tell which job.json board the build is')
                dst = self.tmp / b.name
                shutil.copytree(b, dst, ignore=lambda d, names: [x for x in names if x in HEAVY])
                new, _, _ = pcb_graph.run(dst, out=self.tmp / f'{b.name}.json', quiet=True, board=board)
                self.assertEqual(bgcore.core_problems(new), [], f'{b.name}: rebuilt build breaks the core')
                self.assertEqual(new['graph'].get('domain'), 'pcb')
                og, ng = base['graph'], new['graph']
                self.assertEqual(sorted(c['label'] for c in ng['components']), sorted(c['label'] for c in og['components']),
                                 f'{b.name}: parts changed')
                self.assertEqual(members(ng), members(og), f'{b.name}: net membership changed')
                cx = lambda g: sorted((i['rule'], i.get('subject_key') or '') for i in (g.get('cross_checks') or {}).get('items', []))
                self.assertEqual(cx(ng), cx(og), f'{b.name}: cross-checks changed')
                n += 1
        if not n:
            self.skipTest('no bundle with a build pcb_graph.py wrote')


if __name__ == '__main__':
    unittest.main()
