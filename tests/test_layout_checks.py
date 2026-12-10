"""Confirming schematic findings against the layout: net labels named like power ports, PcbDoc nets, and
Altium DRC short-circuit lines judged by net and hole plating. Made-up records only."""
import tempfile, unittest
from pathlib import Path
from unittest import mock

import helpers  # noqa: F401  (puts the scripts on sys.path)
import altium, altium_pcb, pcb_checks


def sheet(*objs):
    """Records of one sheet: index 0 is the header, OWNERINDEX counts from index 1."""
    return [dict(RECORD='31')] + [dict(o) for o in objs]


def comp(ref):
    return [dict(RECORD='1', CURRENTPARTID='1'), dict(RECORD='34', OWNERINDEX=None, TEXT=ref)]


def board(power_on_sheet):
    """R1 pin 1 at (0,0) on a GND power port; U1 pin 1 at (100,0) on a net label "GND" on the same sheet
    (power_on_sheet) or on a second sheet that has no GND power port."""
    a = sheet(dict(RECORD='1', CURRENTPARTID='1'), dict(RECORD='34', OWNERINDEX='0', TEXT='R1'),
              dict(RECORD='2', OWNERINDEX='0', DESIGNATOR='1', **{'LOCATION.X': '0', 'LOCATION.Y': '0'}),
              dict(RECORD='17', TEXT='GND', **{'LOCATION.X': '0', 'LOCATION.Y': '0'}))
    u = [dict(RECORD='1', CURRENTPARTID='1'), dict(RECORD='34', TEXT='U1'),
         dict(RECORD='2', DESIGNATOR='1', **{'LOCATION.X': '100', 'LOCATION.Y': '0'}),
         dict(RECORD='25', TEXT='GND', **{'LOCATION.X': '100', 'LOCATION.Y': '0'})]
    if power_on_sheet:
        n = len(a) - 1
        u[1]['OWNERINDEX'] = u[2]['OWNERINDEX'] = str(n)
        return {'a.SchDoc': a + u}
    u[1]['OWNERINDEX'] = u[2]['OWNERINDEX'] = '0'
    return {'a.SchDoc': a, 'b.SchDoc': sheet(*u)}


def read(recs, scope='hierarchical'):
    with mock.patch.object(altium, 'records', lambda fn: recs[fn]):
        return altium.read_board(list(recs), scope)


def net_of(nets, pin):
    return next(i for i, n in enumerate(nets) if pin in n['pins'])


class NetLabelLikePowerPort(unittest.TestCase):
    def test_label_joins_power_port_on_its_sheet(self):
        _, _, nets, issues, _ = read(board(True))
        self.assertEqual(net_of(nets, ('R1', '1')), net_of(nets, ('U1', '1')))
        self.assertFalse([i for i in issues if i['type'] == 'label_named_like_power_port'])

    def test_label_without_port_on_its_sheet_is_reported(self):
        _, _, nets, issues, _ = read(board(False))
        self.assertNotEqual(net_of(nets, ('R1', '1')), net_of(nets, ('U1', '1')))
        self.assertEqual([i['type'] for i in issues], ['label_named_like_power_port'])

    def test_global_scope_joins_across_sheets(self):
        _, _, nets, _, _ = read(board(False), 'global')
        self.assertEqual(net_of(nets, ('R1', '1')), net_of(nets, ('U1', '1')))


def pad(ref, name, net, x, y, hole=0.0, plated=True, layer='MULTILAYER'):
    return dict(ref=ref, pad=name, net=net, x=x, y=y, hole=hole, plated=plated, layer=layer)


SQUARE = [(-500.0, -500.0), (5000.0, -500.0), (5000.0, 5000.0), (-500.0, 5000.0)]
PCB = dict(origin=(0.0, 0.0), layer_names={'TOP': 'TOP', 'PWR': 'MID1', 'BOTTOM': 'BOTTOM'}, nets=[],
           pours=[dict(layer='TOP', net='GND', outline=SQUARE), dict(layer='MID1', net='3.3V', outline=SQUARE),
                  dict(layer='BOTTOM', net='GND', outline=SQUARE)],
           pads=[pad('J1', '', None, 100.0, 200.0, hole=25.6, plated=False),     # locating peg, non-plated
                 pad('J1', 'S1', None, 300.0, 200.0, hole=20.0),                 # plated shell leg, no net
                 pad('TP1', '1', 'GND', 600.0, 200.0, hole=30.0),                # plated, GND only
                 pad('R1', '1', 'GND', 900.0, 100.0, layer='TOP'), pad('U1', '1', 'GND', 950.0, 100.0, layer='TOP')])


def drc_text(*pads_):
    lines = ['Protel Design System Design Rule Check', 'Processing Rule : Short-Circuit Constraint (Allowed=No) (All),(All)']
    for ref, name, x, y, layers in pads_:
        for ly in layers:
            lines.append(f'   Violation between Short-Circuit Constraint: Between Pad {ref}-{name}({x}mil,{y}mil) on '
                         f'Multi-Layer And Polygon Region (12 hole(s)) {ly} Location : [X = 0mil][Y = 0mil]')
    return '\n'.join(lines) + '\n'


class DrcShorts(unittest.TestCase):
    def judge(self, *pads_):
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / 'Design Rule Check - x.drc'
            p.write_text(drc_text(*pads_), encoding='utf-8')
            return {s['subject']: s for s in altium_pcb.drc_shorts(str(p), PCB)}

    def test_non_plated_hole_is_not_a_short(self):
        s = self.judge(('J1', '', '100.000', '200.000', ['TOP', 'PWR', 'BOTTOM']))['J1-']
        self.assertEqual(s['verdict'], 'no_short')
        self.assertEqual(s['violations'], 3)
        self.assertEqual(s['pour_nets'], {'BOTTOM': ['GND'], 'PWR': ['3.3V'], 'TOP': ['GND']})

    def test_plated_pad_across_two_nets_is_a_short(self):
        s = self.judge(('J1', 'S1', '300.000', '200.000', ['TOP', 'PWR']))['J1-S1']
        self.assertEqual(s['verdict'], 'short')
        self.assertEqual(s['nets'], ['3.3V', 'GND'])

    def test_pours_of_one_net_are_not_a_short(self):
        s = self.judge(('TP1', '1', '600.000', '200.000', ['TOP', 'BOTTOM']))['TP1-1']
        self.assertEqual(s['verdict'], 'no_short')

    def test_pad_not_in_layout_is_unknown(self):
        s = self.judge(('J9', '1', '4000.000', '4000.000', ['TOP']))['J9-1']
        self.assertEqual(s['verdict'], 'unknown')

    def test_html_report_reads_the_same(self):
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / 'Design Rule Check - x.html'
            p.write_text('<html><body><table>' + ''.join(f'<tr><td>{ln}</td></tr>' for ln in
                         drc_text(('J1', '', '100.000', '200.000', ['TOP', 'PWR'])).splitlines()) + '</table></body></html>',
                         encoding='utf-8')
            s = altium_pcb.drc_shorts(str(p), PCB)
        self.assertEqual([(x['subject'], x['violations'], x['verdict']) for x in s], [('J1-', 2, 'no_short')])


class LayoutCrossCheck(unittest.TestCase):
    """pcb_checks marks a graph finding the layout contradicts, and reports where the nets differ."""
    def graph(self):
        comps = [dict(id=f'C::{r}', label=r, element_type=t, dnp=False) for r, t in
                 (('R1', 'resistor'), ('U1', 'ic'), ('D1', 'diode'))]
        nets = [dict(id='N::GND', label='GND', net_class='ground'), dict(id='N::GND#2', label='GND#2', net_class='signal'),
                dict(id='N::SIG', label='SIG', net_class='signal')]
        pins = [dict(source='C::R1', target='N::GND', pin='1'), dict(source='C::U1', target='N::GND#2', pin='1'),
                dict(source='C::R1', target='N::SIG', pin='2'), dict(source='C::U1', target='N::SIG', pin='2')]
        return dict(board='B1', components=comps, nets=nets, pins=pins)

    def test_layout_net_differs(self):
        g = self.graph()
        X = pcb_checks.Ctx(g)
        F = pcb_checks.Findings()
        with mock.patch.object(altium_pcb, 'read_pcbdoc', lambda p: PCB):
            odd_pins, odd_nets = pcb_checks.layout(F, X, Path('x.PcbDoc'), None)
        self.assertEqual(odd_pins, {('U1', '1')})
        self.assertEqual(odd_nets, {'N::GND#2'})
        f = [f for f in F.items if f['rule'] == 'pcb_layout_net_differs']
        self.assertEqual(len(f), 1)
        self.assertIn('GND#2', f[0]['detail'])


# ---------------------------------------------------------------- multichannel layouts: board designators
import struct  # noqa: E402
import pcb_graph  # noqa: E402


def _sub(b):
    return struct.pack('<I', len(b)) + b


def text6(comp, txt, designator):
    """One Texts6 record: type byte, text block (component u16 at 7, is-comment at 40, is-designator at 41),
    then the text as a Pascal string."""
    blk = bytearray(252); blk[0] = 33
    struct.pack_into('<H', blk, 7, comp)
    blk[40], blk[41] = (0, 1) if designator else (1, 0)
    t = txt.encode('latin1')
    return b'\x05' + _sub(bytes(blk)) + _sub(bytes([len(t)]) + t)


def pad6(name, net, comp):
    """One Pads6 record: type byte, six sub-records; the first the pad name, the fifth the pad block."""
    m = bytearray(61)
    struct.pack_into('<H', m, 3, net); struct.pack_into('<H', m, 7, comp)
    nm = name.encode('latin1')
    subs = [bytes([len(nm)]) + nm, b'', b'', b'', bytes(m), b'']
    return b'\x02' + b''.join(_sub(x) for x in subs)


def text_records(*recs):
    return b''.join(_sub(('|' + '|'.join(f'{k}={v}' for k, v in r.items()) + '|\x00').encode('latin1')) for r in recs)


class FakeOle:
    def __init__(self, streams):
        self.streams = streams

    def exists(self, name):
        return name in self.streams

    def openstream(self, name):
        import io
        return io.BytesIO(self.streams[name])

    def close(self):
        pass


def multichannel_pcb():
    """Two channels of one sheet: both components carry SOURCEDESIGNATOR=C1; the designator texts say
    C1A and C1B. A comment text owned by C1A must not be read as its designator."""
    comps = text_records(dict(SOURCEDESIGNATOR='C1', SOURCEHIERARCHICALPATH='Top/Ch_1'),
                         dict(SOURCEDESIGNATOR='C1', SOURCEHIERARCHICALPATH='Top/Ch_2'))
    return {'Components6/Data': comps,
            'Nets6/Data': text_records(dict(NAME='IN_A'), dict(NAME='IN_B'), dict(NAME='GND')),
            'Texts6/Data': text6(0, '100nF', False) + text6(0, 'C1A', True) + text6(1, 'C1B', True)
                           + text6(0xFFFF, '+10dB', False),
            'Pads6/Data': pad6('1', 0, 0) + pad6('2', 2, 0) + pad6('1', 1, 1) + pad6('2', 2, 1)}


class MultichannelDesignators(unittest.TestCase):
    def read(self, streams):
        with mock.patch.object(altium_pcb.olefile, 'isOleFile', lambda p: True), \
                mock.patch.object(altium_pcb.olefile, 'OleFileIO', lambda p: FakeOle(streams)):
            return altium_pcb.read_pcbdoc('board.PcbDoc')

    def test_pads_take_the_board_designator(self):
        nets = altium_pcb.pcb_nets(self.read(multichannel_pcb()))
        self.assertEqual(nets['IN_A'], {('C1A', '1')})
        self.assertEqual(nets['IN_B'], {('C1B', '1')})
        self.assertEqual(nets['GND'], {('C1A', '2'), ('C1B', '2')})

    def test_without_designator_texts_falls_back_to_source_designator(self):
        streams = multichannel_pcb(); del streams['Texts6/Data']
        refs = {p['ref'] for p in self.read(streams)['pads']}
        self.assertEqual(refs, {'C1'})


# ---------------------------------------------------------------- hidden "DNI" comment
def dni_sheet(hidden):
    """R1 with Comment=DNI (hidden or shown) and a shown part number; R2 with a shown Comment=DNP."""
    return sheet(dict(RECORD='1', CURRENTPARTID='1', LIBREFERENCE='RES'), dict(RECORD='34', OWNERINDEX='0', TEXT='R1'),
                 dict(RECORD='41', OWNERINDEX='0', NAME='Comment', TEXT='DNI', **({'ISHIDDEN': 'T'} if hidden else {})),
                 dict(RECORD='41', OWNERINDEX='0', NAME='Manufacturer Part Number', TEXT='RC0402-10K'),
                 dict(RECORD='1', CURRENTPARTID='1', LIBREFERENCE='RES'), dict(RECORD='34', OWNERINDEX='4', TEXT='R2'),
                 dict(RECORD='41', OWNERINDEX='4', NAME='Comment', TEXT='DNP'),
                 dict(RECORD='41', OWNERINDEX='4', NAME='Manufacturer Part Number', TEXT='RC0402-0R'))


class HiddenDniComment(unittest.TestCase):
    def bom(self, hidden):
        recs = {'a.SchDoc': dni_sheet(hidden)}
        with mock.patch.object(altium, 'records', lambda fn: recs[fn]):
            comps = altium.read_board(list(recs), 'hierarchical')[0]
        return altium.board_bom(comps)

    def test_hidden_dni_comment_is_fitted(self):
        rows, excluded = self.bom(hidden=True)
        self.assertEqual([r['des'] for r in rows], ['R1'])
        self.assertEqual([e['ref'] for e in excluded], ['R2'])

    def test_shown_dni_comment_is_not_fitted(self):
        rows, excluded = self.bom(hidden=False)
        self.assertEqual(rows, [])
        self.assertEqual(sorted(e['ref'] for e in excluded), ['R1', 'R2'])

    def test_graph_reader_records_hidden_parameters(self):
        recs = {'a.SchDoc': dni_sheet(True)}
        with mock.patch.object(altium, 'records', lambda fn: recs[fn]):
            comps = pcb_graph.schdoc_extras(list(recs))[0]
        self.assertEqual(comps['R1'].get('hidden'), {'Comment'})
        self.assertFalse(comps['R2'].get('hidden'))


if __name__ == '__main__':
    unittest.main()
