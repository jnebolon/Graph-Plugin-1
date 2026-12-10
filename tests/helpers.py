"""Shared paths and helpers for the tests (standard library only)."""
import json, os, shutil, subprocess, sys, tempfile, unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SCRIPTS = ROOT / 'skills' / 'panel-review' / 'scripts'
BOARDGRAPH = SCRIPTS / 'boardgraph'
SAMPLE = ROOT / 'tests' / 'sample'
EXPECTED = ROOT / 'tests' / 'expected'
UPDATE = os.environ.get('UPDATE_EXPECTED') == '1'

for p in (str(SCRIPTS), str(BOARDGRAPH)):
    if p not in sys.path:
        sys.path.insert(0, p)


def run_script(script, *args):
    """Run a plugin script the way a skill does (python -I) and return its stdout; fail the test on error."""
    env = dict(os.environ, PYTHONUTF8='1', PYTHONIOENCODING='utf-8')
    r = subprocess.run([sys.executable, '-I', str(script), *map(str, args)], capture_output=True, text=True,
                       encoding='utf-8', errors='replace', env=env)
    if r.returncode != 0:
        raise AssertionError(f'{Path(script).name} failed ({r.returncode}):\n{r.stdout}\n{r.stderr}')
    return r.stdout


class TempCopy:
    """Copy a sample folder into a fresh temp dir, keeping its folder name (build ids depend on it)."""

    def __init__(self, src):
        self.src = Path(src)

    def __enter__(self):
        self.tmp = tempfile.mkdtemp(prefix='panel-review-test-')
        dst = Path(self.tmp) / self.src.name
        shutil.copytree(self.src, dst)
        return dst

    def __exit__(self, *exc):
        shutil.rmtree(self.tmp, ignore_errors=True)


def load(p):
    return json.loads(Path(p).read_text(encoding='utf-8'))


def check_expected(case, name, actual):
    """Compare `actual` with tests/expected/<name>.json; with UPDATE_EXPECTED=1, rewrite that file instead."""
    p = EXPECTED / f'{name}.json'
    if UPDATE:
        p.parent.mkdir(exist_ok=True)
        p.write_text(json.dumps(actual, indent=1, ensure_ascii=False) + '\n', encoding='utf-8', newline='\n')
        return
    if not p.exists():
        raise unittest.SkipTest(f'{p.name} missing: run with UPDATE_EXPECTED=1 to create it')
    case.maxDiff = None
    case.assertEqual(json.loads(json.dumps(actual)), load(p), f'differs from tests/expected/{p.name} '
                     '(if the change is intended, rerun with UPDATE_EXPECTED=1 and say so in the PR)')
