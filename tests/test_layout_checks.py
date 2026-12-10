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


if __name__ == '__main__':
    unittest.main()
