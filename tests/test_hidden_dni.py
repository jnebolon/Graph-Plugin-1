"""A DNI/DNP Comment that is hidden on the schematic does not mark the part do-not-install. Made-up records only."""
import unittest
from unittest import mock

import helpers  # noqa: F401  (puts the scripts on sys.path)
import altium, pcb_graph


def sheet(hidden):
    """R1 with Comment=DNI (hidden or shown) and a shown part number; R2 with a shown Comment=DNP.
    Index 0 is the header; OWNERINDEX counts from index 1."""
    return [dict(RECORD='31'),
            dict(RECORD='1', CURRENTPARTID='1', LIBREFERENCE='RES'), dict(RECORD='34', OWNERINDEX='0', TEXT='R1'),
            dict(RECORD='41', OWNERINDEX='0', NAME='Comment', TEXT='DNI', **({'ISHIDDEN': 'T'} if hidden else {})),
            dict(RECORD='41', OWNERINDEX='0', NAME='Manufacturer Part Number', TEXT='RC0402-10K'),
            dict(RECORD='1', CURRENTPARTID='1', LIBREFERENCE='RES'), dict(RECORD='34', OWNERINDEX='4', TEXT='R2'),
            dict(RECORD='41', OWNERINDEX='4', NAME='Comment', TEXT='DNP'),
            dict(RECORD='41', OWNERINDEX='4', NAME='Manufacturer Part Number', TEXT='RC0402-0R')]


class HiddenDniComment(unittest.TestCase):
    def bom(self, hidden):
        recs = {'a.SchDoc': sheet(hidden)}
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
        recs = {'a.SchDoc': sheet(True)}
        with mock.patch.object(altium, 'records', lambda fn: recs[fn]):
            comps = pcb_graph.schdoc_extras(list(recs))[0]
        self.assertEqual(comps['R1'].get('hidden'), {'Comment'})
        self.assertFalse(comps['R2'].get('hidden'))


if __name__ == '__main__':
    unittest.main()
