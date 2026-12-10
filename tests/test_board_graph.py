"""Board graph: the core every reader relies on (docs/board-graph-format.md), the panel conversion,
the viewer and the shared analyses, on the made-up samples."""
import unittest

from helpers import BOARDGRAPH, SAMPLE, SCRIPTS, TempCopy, check_expected, load, run_script

CORE_COMPONENT = ('id', 'label', 'element_type', 'part_number', 'bom_status', 'dnp', 'unconnected_pins')
CORE_PIN = ('source', 'target', 'pin', 'pin_name', 'electrical', 'polarity')
CORE_NET = ('id', 'label', 'net_class', 'voltage', 'active_low')
NET_CLASSES = {None, 'power', 'ground', 'bus', 'ac_line', 'ac_neutral', 'protective_earth'}


def core_problems(build):
    """Ways a build breaks the core contract in docs/board-graph-format.md (empty list = conforms)."""
    bad = []
    for k in ('build_id', 'build_no', 'schema_version', 'graph', 'created_at'):
        if k not in build:
            bad.append(f'envelope: no {k}')
    g = build.get('graph') or {}
    if build.get('schema_version') not in ('board-graph/0', 'board-graph/1'):
        bad.append(f"unknown schema_version {build.get('schema_version')}")
    if g.get('build') != build.get('build_no'):
        bad.append('graph.build differs from build_no')
    if g.get('completeness') not in ('complete', 'incomplete'):
        bad.append('graph.completeness')
    comps = {c.get('id') for c in g.get('components', [])}
    nets = {n.get('id') for n in g.get('nets', [])}
    for c in g.get('components', []):
        bad += [f"component {c.get('id')}: no {k}" for k in CORE_COMPONENT if k not in c]
        if not str(c.get('id', '')).startswith('C::') or c.get('id') != f"C::{c.get('label')}":
            bad.append(f"component id {c.get('id')} is not C::<label>")
    for n in g.get('nets', []):
        bad += [f"net {n.get('id')}: no {k}" for k in CORE_NET if k not in n]
        if not str(n.get('id', '')).startswith('N::'):
            bad.append(f"net id {n.get('id')} is not N::<name>")
        if n.get('net_class') not in NET_CLASSES:
            bad.append(f"net {n.get('id')}: net_class {n.get('net_class')}")
    for p in g.get('pins', []):
        bad += [f"pin {p.get('source')}.{p.get('pin')}: no {k}" for k in CORE_PIN if k not in p]
        if p.get('source') not in comps:
            bad.append(f"pin source {p.get('source')} is not a component")
        if p.get('target') not in nets:
            bad.append(f"pin target {p.get('target')} is not a net")
    for f in (g.get('erc') or {}).get('findings', []):
        if not all(f.get(k) for k in ('rule', 'severity', 'detail', 'evidence_hash')):
            bad.append(f"erc finding {f.get('rule')} lacks the finding shape")
    for k, v in g.items():
        if v == '':
            bad.append(f"graph.{k} is '' (absent values are null)")
    return bad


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
