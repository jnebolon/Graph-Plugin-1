"""tools/new_plugin.py: a new plugin made from templates/plugin-starter runs its own tests and finds its example fault."""
import os, shutil, subprocess, sys, tempfile, unittest
from pathlib import Path

from helpers import ROOT, BOARDGRAPH


class Starter(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = Path(tempfile.mkdtemp(prefix='panel-review-starter-'))
        cls.dest = cls.tmp / 'demo'
        r = subprocess.run([sys.executable, str(ROOT / 'tools' / 'new_plugin.py'), str(cls.dest), '--name', 'demo-checks',
                            '--description', 'Demo checks', '--with-viewer'], capture_output=True, text=True)
        assert r.returncode == 0, r.stderr

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.tmp, ignore_errors=True)

    def test_no_placeholders_left(self):
        for p in self.dest.rglob('*'):
            self.assertNotIn('__plugin__', p.name)
            if p.is_file() and p.suffix in ('.py', '.md', '.json', '.yml', '.txt', ''):
                t = p.read_text(encoding='utf-8')
                for k in ('__plugin__', '__title__', '__description__', '__author__'):
                    self.assertNotIn(k, t, f'{p.relative_to(self.dest)} still has {k}')

    def test_library_is_this_repos(self):
        bg = self.dest / 'skills' / 'demo-checks' / 'scripts' / 'boardgraph'
        for f in ('bgcore.py', 'make_viewer.py', 'board_viewer.py'):
            self.assertEqual((bg / f).read_bytes(), (BOARDGRAPH / f).read_bytes(), f)

    def test_new_plugin_tests_pass(self):
        env = dict(os.environ, PYTHONUTF8='1')
        r = subprocess.run([sys.executable, '-m', 'unittest', 'discover', '-s', 'tests', '-t', 'tests'], cwd=self.dest,
                           capture_output=True, text=True, env=env)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn('Ran 2 tests', r.stderr)

    def test_refuses_existing_folder_and_bad_name(self):
        for args in ([str(self.dest), '--name', 'x-y'], [str(self.tmp / 'new'), '--name', 'Bad Name']):
            r = subprocess.run([sys.executable, str(ROOT / 'tools' / 'new_plugin.py'), *args], capture_output=True, text=True)
            self.assertNotEqual(r.returncode, 0)


if __name__ == '__main__':
    unittest.main()
