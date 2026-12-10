"""Board graph: the core every reader relies on (docs/board-graph-format.md), the panel conversion,
the viewer and the shared analyses, on the made-up samples."""
import unittest

from helpers import BOARDGRAPH, SAMPLE, SCRIPTS, TempCopy, check_expected, load, run_script

import bgcore

core_problems = bgcore.core_problems


class SampleBuildsConform(unittest.TestCase):
    def test_pcb_sample(self):
        for b in load(SAMPLE / 'sample-pcb' / 'board-graph' / 'builds.json'):
            self.assertEqual(core_problems(b), [])


class PanelConversion(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.copy = TempCopy(SAMPLE / 'sample-panel')
        cls.job = cls.copy.__enter__()
        cls.out = cls.job.parent / 'panel_builds.json'
        run_script(BOARDGRAPH / 'panel_to_board_graph.py', cls.job, cls.out)
        cls.builds = load(cls.out)
        cls.g = cls.builds[0]['graph']

    @classmethod
    def tearDownClass(cls):
        cls.copy.__exit__()

    def test_conforms_to_core(self):
        self.assertEqual(core_problems(self.builds[0]), [])

    def test_matches_expected(self):
        g = self.g
        check_expected(self, 'sample-panel-build', dict(
            build_id=self.builds[0]['build_id'], schema_version=self.builds[0]['schema_version'], board=g['board'],
            domain=g['domain'],
            components=[[c['label'], c['element_type'], c['part_number'], c['bom_status']] for c in g['components']],
            nets=[[n['label'], n['net_class'], n['voltage']] for n in g['nets']],
            pins=[[p['source'], p['pin'], p['target']] for p in g['pins']],
            findings=[[f['severity'], f['rule'], f['subject_key']] for f in g['erc']['findings']],
            ext_panel_keys=sorted(g['ext']['panel'])))

    def test_panel_specifics(self):
        g = self.g
        self.assertEqual(g['domain'], 'panel')
        pins = {(p['source'], p['pin']) for p in g['pins']}
        self.assertIn(('C::K1', 'COIL/A1'), pins, 'sub-elements are written ELEMENT/pin')
        self.assertIn('C::SUPPLY', {c['id'] for c in g['components']}, 'a tag on a net but not in the device list is unlisted')
        cls = {n['label']: n['net_class'] for n in g['nets']}
        self.assertEqual(cls['L1'], 'ac_line', 'line class is carried through a 2-pin breaker')
        self.assertEqual(cls['PE'], 'protective_earth')
        self.assertNotIn('other_panel_rule', {f['rule'] for f in g['erc']['findings']}, "another panel's findings")
        self.assertEqual(len(g['ext']['panel']['wires']), 7)


class Viewer(unittest.TestCase):
    def test_viewer_embeds_both_samples(self):
        with TempCopy(SAMPLE) as folder:
            out = folder / 'viewer.html'
            run_script(SCRIPTS / 'pcb_checks.py', folder / 'sample-pcb', '--quiet')
            # the panel sample has no board-graph/ yet: the viewer converts it (in the temp copy)
            run_script(BOARDGRAPH / 'board_viewer.py', folder, '--out', out)
            html = out.read_text(encoding='utf-8')
            self.assertNotIn('__DATA__', html)
            self.assertIn('SAMPLE-SENSOR', html)
            self.assertIn('panel-a', html)
            self.assertIn('protection_not_referenced', html, 'PCB findings.json or build findings are embedded')

    def test_viewer_links_datasheets(self):
        with TempCopy(SAMPLE / 'sample-pcb') as bundle:
            (bundle / 'specs').mkdir()
            (bundle / 'specs' / 'Maker_MCU-0001_datasheet.pdf').write_bytes(b'%PDF-1.4\n')
            (bundle / 'datasheets.csv').write_text(
                'part_number,doc_number,file,status\n'
                'mcu 0001,000123,Maker_MCU-0001_datasheet.pdf,in library\n'   # case, spaces and hyphens ignored
                'SNS-0002,000124,not_in_specs.pdf,in library\n', encoding='utf-8')
            before = (bundle / 'board-graph' / 'builds.json').read_bytes()
            out = bundle / 'viewer.html'
            run_script(BOARDGRAPH / 'board_viewer.py', bundle, '--out', out)
            html = out.read_text(encoding='utf-8')
            self.assertIn('"datasheets":[{"doc":"000123","file":"Maker_MCU-0001_datasheet.pdf","status":"in library",'
                          '"href":"specs/Maker_MCU-0001_datasheet.pdf","url":null}]', html)
            self.assertIn('"datasheets":[{"doc":"000124","file":"not_in_specs.pdf","status":"in library","href":null,"url":null}]', html,
                          'a file that is not in specs/ gets no link')
            self.assertEqual(html.count('"datasheets":'), 3, 'only listed parts (U1, U2, U3) get datasheets')
            self.assertEqual((bundle / 'board-graph' / 'builds.json').read_bytes(), before, 'builds.json is only read')
            run_script(BOARDGRAPH / 'board_viewer.py', bundle, '--out', out, '--datasheet-url', 'https://library.example.com/docs/{doc}')
            html = out.read_text(encoding='utf-8')
            self.assertIn('"url":"https://library.example.com/docs/000123"', html)
            self.assertIn('"url":"https://library.example.com/docs/000124"', html, 'a library link needs no local file')
            (bundle / 'datasheets.csv').write_text('part_number,doc_number,file,status,doc_id' + chr(10)
                                                   + 'MCU-0001,000123,x.pdf,in library,ab-12' + chr(10)
                                                   + 'SNS-0002,000124,y.pdf,in library,' + chr(10), encoding='utf-8')
            run_script(BOARDGRAPH / 'board_viewer.py', bundle, '--out', out, '--datasheet-url', 'https://library.example.com/d/{doc_id}')
            html = out.read_text(encoding='utf-8')
            self.assertIn('"url":"https://library.example.com/d/ab-12"', html)
            self.assertIn('"doc":"000124","file":"y.pdf","status":"in library","href":null,"url":null', html, 'no doc_id, no link')

    def test_viewer_list_writes_nothing(self):
        with TempCopy(SAMPLE) as folder:
            out = run_script(BOARDGRAPH / 'board_viewer.py', folder, '--list')
            self.assertIn('sample-pcb', out)
            self.assertFalse((folder / 'sample-panel' / 'board-graph').exists())


class SharedAnalyses(unittest.TestCase):
    def test_runs_on_pcb_sample(self):
        out = run_script(BOARDGRAPH / 'shared_analyses.py', SAMPLE / 'sample-pcb')
        self.assertIn('SAMPLE-SENSOR', out)


if __name__ == '__main__':
    unittest.main()
