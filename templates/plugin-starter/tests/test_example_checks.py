"""The example check on the made-up sample board in tests/sample/ (no real design)."""
import hashlib, json, os, shutil, subprocess, sys, tempfile, unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / 'skills' / '__plugin__' / 'scripts' / 'example_checks.py'
SAMPLE = ROOT / 'tests' / 'sample' / 'sample-pcb'


class ExampleChecks(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.bundle = self.tmp / SAMPLE.name
        shutil.copytree(SAMPLE, self.bundle)

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def run_script(self):
        env = dict(os.environ, PYTHONUTF8='1')
        r = subprocess.run([sys.executable, '-I', str(SCRIPT), str(self.bundle)], capture_output=True, text=True, env=env)
        self.assertEqual(r.returncode, 0, r.stderr)
        return json.loads((self.bundle / 'board-graph' / '__plugin__-findings.json').read_text(encoding='utf-8'))

    def test_findings(self):
        doc = self.run_script()
        fs = doc['boards'][0]['findings']
        # U3's supply pin sits on VREG_OUT, which has no capacitor to ground; U1 and U2 are decoupled by C3.
        self.assertEqual([f['subject_key'] for f in fs], ['ic_power_pin_not_decoupled:ref=U3;pin=4'])
        for f in fs:
            for k in ('rule', 'severity', 'detail', 'subject_key', 'evidence_hash', 'status'):
                self.assertTrue(f.get(k), k)

    def test_user_records_untouched(self):
        bg = self.bundle / 'board-graph'
        before = {p.name: hashlib.sha256(p.read_bytes()).hexdigest() for p in bg.iterdir()}
        self.run_script()
        for name, h in before.items():
            self.assertEqual(hashlib.sha256((bg / name).read_bytes()).hexdigest(), h, name)


if __name__ == '__main__':
    unittest.main()
