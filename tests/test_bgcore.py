"""bgcore: the shared board-graph helpers other plugins copy."""
import tempfile, unittest
from pathlib import Path

from helpers import SAMPLE, TempCopy

import bgcore


def build(board, no, domain=None):
    g = dict(board=board, build=no)
    if domain:
        g['domain'] = domain
    return dict(build_no=no, graph=g)


class Latest(unittest.TestCase):
    def test_highest_build_per_board_in_first_seen_order(self):
        bs = [build('A', 1), build('B', 1), build('A', 3), build('A', 2)]
        self.assertEqual([(b['graph']['board'], b['build_no']) for b in bgcore.latest(bs)], [('A', 3), ('B', 1)])

    def test_domain_filter_and_default(self):
        bs = [build('A', 1), build('P', 1, 'panel'), build('C', 1, 'pcb')]
        self.assertEqual([b['graph']['board'] for b in bgcore.latest(bs, domain='pcb')], ['A', 'C'])
        self.assertEqual(bgcore.domain(bs[0]), 'pcb')
        self.assertEqual(bgcore.domain(bs[1]['graph']), 'panel')


class Findings(unittest.TestCase):
    def test_finding_shape_and_hash(self):
        a = bgcore.finding('r', 'warning', 'd', 'ref=U1', inputs={'x': 1}, ref='U1')
        b = bgcore.finding('r', 'warning', 'other words', 'ref=U1', inputs={'x': 1}, ref='U1')
        c = bgcore.finding('r', 'warning', 'd', 'ref=U1', inputs={'x': 2}, ref='U1')
        self.assertEqual(a['subject_key'], 'r:ref=U1')
        self.assertEqual(a['evidence_hash'], b['evidence_hash'], 'the wording is not evidence')
        self.assertNotEqual(a['evidence_hash'], c['evidence_hash'], 'changed inputs change the hash')
        with self.assertRaises(ValueError):
            bgcore.finding('r', 'fatal', 'd', 'ref=U1')

    def test_canon_hash_ascii_choice(self):
        self.assertNotEqual(bgcore.canon_hash({'v': 'Ω'}), bgcore.canon_hash({'v': 'Ω'}, ensure_ascii=True))

    def test_waivers(self):
        f1 = bgcore.finding('r', 'info', 'd', 'net=SDA')
        f2 = dict(rule='old', severity='info', detail='d', ref='U9')          # no subject_key: an older build
        f3 = bgcore.finding('r', 'info', 'd', 'net=SCL')
        ws = [dict(waiver_id='w1', subject_key='r:net=SDA', evidence_hash=''),
              dict(waiver_id='w2', subject_key='old:ref=U9', evidence_hash=''),
              dict(waiver_id='w3', subject_key='', evidence_hash=f3['evidence_hash'])]
        bgcore.apply_waivers([f1, f2, f3], ws)
        self.assertEqual([f['waiver_id'] for f in (f1, f2, f3)], ['w1', 'w2', 'w3'])
        f2 = dict(rule='old', severity='info', detail='d', ref='U9')
        bgcore.apply_waivers([f2], ws, derive_key=False)
        self.assertEqual(f2['status'], 'open')


class Reading(unittest.TestCase):
    def test_find_and_read_sample(self):
        found = list(bgcore.find_bundles(SAMPLE))
        self.assertEqual([p.name for p in found], ['sample-pcb'])
        self.assertEqual(len(bgcore.load_builds(found[0])), 1)
        self.assertEqual([w['waiver_id'] for w in bgcore.read_waivers(found[0])], ['w-0001'], 'revoked waiver left out')
        self.assertEqual(bgcore.read_findings(found[0]), {})

    def test_missing_files(self):
        with tempfile.TemporaryDirectory() as d:
            self.assertEqual(bgcore.read_waivers(d), [])
            self.assertEqual(list(bgcore.find_bundles(d)), [])


if __name__ == '__main__':
    unittest.main()
