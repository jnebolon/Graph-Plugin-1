"""Every plugin script compiles on the running Python (CI runs this on the oldest supported, 3.9)."""
import unittest

from helpers import ROOT


class Compile(unittest.TestCase):
    def test_all_scripts_compile(self):
        files = sorted((ROOT / 'skills').rglob('*.py')) + sorted((ROOT / 'tools').rglob('*.py')) + sorted((ROOT / 'tests').rglob('*.py')) + sorted((ROOT / 'templates').rglob('*.py'))
        self.assertTrue(files)
        for f in files:
            with self.subTest(file=str(f.relative_to(ROOT))):
                compile(f.read_text(encoding='utf-8'), str(f), 'exec')   # syntax only; writes no .pyc


if __name__ == '__main__':
    unittest.main()
