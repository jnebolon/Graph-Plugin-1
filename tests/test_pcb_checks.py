"""PCB design findings (pcb_checks.py) on the made-up sample board."""
import hashlib, unittest
from pathlib import Path

from helpers import SAMPLE, SCRIPTS, TempCopy, check_expected, load, run_script

import pcb_checks


class PcbChecksOnSample(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.copy = TempCopy(SAMPLE / 'sample-pcb')
        cls.bundle = cls.copy.__enter__()
        bg = cls.bundle / 'board-graph'
        cls.before = {p.name: hashlib.sha256(p.read_bytes()).hexdigest() for p in bg.iterdir()}
        cls.out = run_script(SCRIPTS / 'pcb_checks.py', cls.bundle)
        cls.doc = load(bg / 'findings.json')
        cls.board = cls.doc['boards'][0]
        cls.findings = cls.board['findings']

    @classmethod
    def tearDownClass(cls):
        cls.copy.__exit__()

    def test_findings_match_expected(self):
        got = [[f['severity'], f['rule'], f['subject_key'], f['status'], f.get('source')] for f in self.findings]
        check_expected(self, 'sample-pcb-findings', got)

    def test_every_graph_rule_has_a_category(self):
        for f in self.findings:
            self.assertIn(f['rule'], pcb_checks.CAT, f['rule'])

    def test_planted_faults_found(self):
        rules = {f['rule'] for f in self.findings}
        for r in ('open_drain_no_pullup', 'control_pin_only_external', 'diff_pair_polarity', 'cap_rating_below_rail',
                  'protection_not_referenced', 'single_pin_net', 'single_live_pin_net', 'component_pins_single_net',
                  'unconnected_symbol_pins', 'inconsistent_pin_type_across_instances', 'power_pin_on_unclassified_net',
                  'bom_description_conflict', 'bom_quantity_mismatch', 'diode_polarity_unknown'):
            self.assertIn(r, rules)

    def test_pulled_up_line_not_flagged(self):
        self.assertFalse([f for f in self.findings if f['rule'].startswith('open_drain') and f.get('net') == 'SCL'])

    def test_waivers(self):
        by_key = {f['subject_key']: f for f in self.findings}
        self.assertTrue(by_key['single_pin_net:net=NC_1']['waived'])
        self.assertEqual(by_key['single_pin_net:net=NC_1']['waiver_id'], 'w-0001')
        self.assertFalse(by_key['unconnected_symbol_pins:ref=U1']['waived'], 'a revoked waiver must not apply')
        self.assertEqual(self.board['waived'], 1)

    def test_findings_have_the_shared_shape(self):
        for f in self.findings:
            for k in ('rule', 'severity', 'detail', 'subject_key', 'evidence_hash', 'category', 'basis', 'status'):
                self.assertTrue(f.get(k), f'{f["rule"]} has no {k}')
            self.assertTrue(f['subject_key'].startswith(f['rule'] + ':'))
            self.assertIn(f['severity'], ('error', 'warning', 'info'))

    def test_deterministic(self):
        again, _ = pcb_checks.check(load(self.bundle / 'board-graph' / 'builds.json')[0]['graph'], [])
        self.assertEqual(sorted(f['evidence_hash'] for f in again), sorted(f['evidence_hash'] for f in self.findings))

    def test_user_records_untouched(self):
        bg = self.bundle / 'board-graph'
        for name in ('builds.json', 'waivers.csv'):
            self.assertEqual(hashlib.sha256((bg / name).read_bytes()).hexdigest(), self.before[name], name)
        self.assertTrue((bg / 'design_checks.csv').exists())

    def test_panel_builds_skipped(self):
        self.assertEqual(pcb_checks.latest([dict(build_no=1, graph=dict(board='p', domain='panel'))]), [])


if __name__ == '__main__':
    unittest.main()
