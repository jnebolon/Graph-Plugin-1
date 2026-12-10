"""Net labels named like power ports (altium.py). Made-up records only."""
import unittest
from unittest import mock

import helpers  # noqa: F401  (puts the scripts on sys.path)
import altium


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


if __name__ == '__main__':
    unittest.main()
