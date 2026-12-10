"""Write the made-up sample jobs used by the tests. No real design is in them.

    python tests/sample/make_sample.py

sample-pcb/    one PCB board ("SAMPLE-SENSOR", board-graph/0 as pcb_graph.py writes it) with a fault
               planted for most PCB rules, and one waiver.
sample-panel/  one control panel ("panel-a") as the panel review leaves it: job.json and
               _panel-review/deliver/panel-a_panel_graph.json + design_checks.csv + load_budget.csv.

Edit this script, not the JSON it writes, then rerun it and update the expected results
(UPDATE_EXPECTED=1 python -m unittest discover -s tests -t tests; see tests/README.md).
"""
import csv, json, uuid
from pathlib import Path

HERE = Path(__file__).resolve().parent
NS = uuid.UUID('00000000-0000-4000-8000-000000000001')
CREATED = '2026-01-01T00:00:00+00:00'


def write_json(p, obj):
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(obj, indent=1, ensure_ascii=False) + '\n', encoding='utf-8', newline='\n')


def write_csv(p, header, rows):
    p.parent.mkdir(parents=True, exist_ok=True)
    with p.open('w', newline='', encoding='utf-8') as fh:
        w = csv.writer(fh, lineterminator='\n')
        w.writerow(header)
        w.writerows(rows)


# ------------------------------------------------------------------------------------------- PCB
# ref: (element_type, part_number, description, lib_ref, bom_line, dnp, unconnected_pins)
PARTS = {
    'U1': ('ic', 'MCU-0001', 'Microcontroller, 3.3 V', 'MCU-SAMPLE', 1, False, ['7']),
    'U2': ('ic', 'SNS-0002', 'I2C temperature sensor', 'SENSOR-SAMPLE', 2, False, []),
    'U3': ('ic', 'SNS-0002', 'I2C temperature sensor', 'SENSOR-SAMPLE', 2, False, []),
    'R1': ('resistor', 'RES-4K7', 'RES 4.7k 1% 0402', None, 3, False, []),
    'R2': ('resistor', 'RES-10K', 'RES 10k 1% 0402', None, 4, False, []),
    'R3': ('resistor', 'RES-0R', 'RES 0R 0402', None, 5, False, []),
    'R9': ('resistor', 'RES-10K', 'RES 10k 1% 0402', None, 4, True, []),
    'C1': ('capacitor', 'CAP-10U-6V3', 'CAP CER 10uF 6.3V X5R 0603', None, 6, False, []),
    'C2': ('capacitor', 'CAP-T22U-16V', 'CAP TANT 22uF 16V 1206', None, 7, False, []),
    'C3': ('capacitor', 'CAP-100N', 'CAP CER 100nF 16V 25V X7R 0402', None, 8, False, []),
    'D1': ('diode', 'TVS-5V0', 'TVS DIODE 5V SOD-323', None, 9, False, []),
    'D2': ('led', 'LED-GRN', 'LED GREEN 0603', None, 10, False, []),
    'J1': ('connector', 'CONN-USB', 'USB micro-B receptacle', None, 11, False, []),
    'TP1': ('testpoint', None, None, None, None, False, []),
}
# net: (net_class, voltage, [(ref, pin, pin_name, electrical)])
NETS = {
    '+3V3': ('power', 3.3, [('U1', '1', 'VDD', 'Power'), ('U2', '4', 'VDD', 'Power'), ('R1', '2', None, 'Passive'),
                            ('R2', '2', None, 'Passive'), ('C3', '1', None, 'Passive'), ('TP1', '1', None, 'Passive')]),
    '+12V': ('power', 12.0, [('J1', '1', 'VBUS', 'Passive'), ('C1', '1', None, 'Passive'), ('C2', '1', None, 'Passive')]),
    'GND': ('ground', None, [('U1', '2', 'VSS', 'Power'), ('U2', '5', 'GND', 'Power'), ('U3', '5', 'GND', 'Power'),
                             ('C1', '2', None, 'Passive'), ('C2', '2', None, 'Passive'), ('C3', '2', None, 'Passive'),
                             ('J1', '5', 'GND', 'Passive'), ('D2', '2', None, 'Passive'),
                             ('R3', '1', None, 'Passive'), ('R3', '2', None, 'Passive')]),
    # SDA has no pull-up anywhere: open_drain_no_pullup. SCL is pulled up through R1: no finding.
    'SDA': (None, None, [('U1', '3', 'SDA', 'IO'), ('U2', '1', 'SDA', 'Input'), ('U3', '1', 'SDA', 'IO'), ('D1', '1', None, 'Passive')]),
    'SCL': (None, None, [('U1', '4', 'SCL', 'Output'), ('U2', '2', 'SCL', 'Input'), ('U3', '2', 'SCL', 'Input'), ('R1', '1', None, 'Passive')]),
    # NRST is driven only from the connector: control_pin_only_external.
    'NRST': (None, None, [('U1', '5', 'NRST', 'Input'), ('J1', '4', 'RST', 'Passive')]),
    # USB pair with U1's legs swapped: diff_pair_polarity. D1 sits on signals only: protection_not_referenced.
    'USB_DP': (None, None, [('U1', '10', 'USB_DM', 'IO'), ('J1', '3', 'D+', 'Passive'), ('D1', '2', None, 'Passive')]),
    'USB_DM': (None, None, [('U1', '11', 'USB_DP', 'IO'), ('J1', '2', 'D-', 'Passive')]),
    'LED_A': (None, None, [('U1', '6', 'PA6', 'IO'), ('D2', '1', None, 'Passive')]),
    # one pin of an IC with a stub: single_pin_net info (waived); a resistor end going nowhere: warning.
    'NC_1': (None, None, [('U3', '3', 'ADDR', 'Input')]),
    'R2_END': (None, None, [('R2', '1', None, 'Passive')]),
    # U1 and a DNI resistor only: single_live_pin_net.
    'SPARE': (None, None, [('U1', '9', 'PA9', 'IO'), ('R9', '1', None, 'Passive')]),
    'SPARE_GND': ('ground', None, [('R9', '2', None, 'Passive')]),
    # power pins on a net with no rail name: power_pin_on_unclassified_net.
    'VREG_OUT': (None, None, [('U3', '4', 'VDD', 'Power'), ('U1', '8', 'VREG', 'Output')]),
}


def pcb_build():
    comps, pins, nets = [], [], []
    used = {}
    for n, (cls, v, members) in NETS.items():
        nets.append(dict(id=f'N::{n}', label=n, net_class=cls, net_class_source=f'rule:{cls}' if cls else None,
                         voltage=v, voltage_source='name' if v is not None else None, active_low=False))
        for ref, pin, name, el in members:
            used.setdefault(ref, set()).add(pin)
            pins.append(dict(pin=pin, source=f'C::{ref}', target=f'N::{n}', pin_name=name, electrical=el,
                             electrical_source='schematic', polarity=None, polarity_source=None,
                             function=None, function_source=None))
    # U3's pin 1 is typed IO, U2's Input, on the same symbol: inconsistent_pin_type_across_instances.
    for ref, (et, pn, desc, lib, line, dnp, unc) in PARTS.items():
        comps.append(dict(id=f'C::{ref}', label=ref, element_type=et, part_number=pn, manufacturer=None,
                          description=desc, lib_ref=lib, bom_line=line,
                          bom_status='dnp' if dnp else ('exempt' if line is None else 'present'),
                          dnp=dnp, dnp_source='comment' if dnp else None, sheet='Main', datasheet=None,
                          unconnected_pins=unc, value=None, footprint=None, model_status='none'))
    cross = [dict(rule='bom_quantity_mismatch', severity='warning',
                  detail='BOM line 4 (RES-10K): quantity 1 but 2 designators (R2, R9).',
                  subject_key='bom_quantity_mismatch:bom_line=4', evidence_hash='0' * 64, ref=None, mpn='RES-10K')]
    graph = dict(board='SAMPLE-SENSOR', build=1, mode='hookup', schema_version='board-graph/0', completeness='complete',
                 components=comps, pins=pins, nets=nets,
                 erc=dict(count=0, findings=[], by_severity=dict(error=0, warning=0, info=0)),
                 cross_checks=dict(count=len(cross), items=cross, skipped=[], by_severity=dict(error=0, warning=1, info=0)),
                 summary=dict(components=len(comps), nets=len(nets), pin_instances=len(pins)),
                 provenance=dict(schema='provenance/1', members=[]),
                 conventions=dict(schema='Made-up sample for the tests; not a real board.'))
    return [dict(build_id=str(uuid.uuid5(NS, 'SAMPLE-SENSOR/1')), build_no=1, schema_version='board-graph/0', mode='hookup',
                 incomplete=False, graph=graph, compact=None,
                 summary=dict(components=len(comps), nets=len(nets), pin_instances=len(pins), completeness='complete'),
                 sources=dict(board='SAMPLE-SENSOR', bundle_id=str(uuid.uuid5(NS, 'SAMPLE-SENSOR')), members=[],
                              versions=dict(builder='tests/sample/make_sample.py')),
                 created_at=CREATED)]


# ------------------------------------------------------------------------------------------- panel
def panel_graph():
    dev = lambda cat, pins, pn, pos, desc: dict(
        category=cat, pins=pins, functions=[], sheets=[1], pn=[pn] if pn else [], in_bom=bool(pos),
        bom=[dict(pos=pos, pn=pn, qty='1', supplier='Example Co', description=desc)] if pos else [],
        pin_aliases={}, datasheets=[dict(file=f'{pn}.pdf', doc_number='000001', in_pdf_swallow=True)] if pn else [])
    devices = {
        'CB1': dev('circuit_breaker', ['1', '2'], 'CB-2A', '1', 'Circuit breaker 1P 2 A'),
        'PS1': dev('power_supply', ['L/+', 'N/-', '+', '-', 'G'], 'PSU-24V', '2', 'Power supply 24 V DC 2.5 A'),
        'K1': dev('relay', ['A1', 'A2', '11', '14'], 'RLY-24DC', '3', 'Relay 24 V DC coil'),
        'X1': dev('terminal_strip', ['1', '2', '3', 'PE'], 'TB-4', '4', 'Terminal block'),
    }
    nets = [
        ('N1', 'L1', ['SUPPLY:L1', 'CB1:1']),
        ('N2', 'L1-PROT', ['CB1:2', 'PS1:L/+']),
        ('N3', 'N', ['SUPPLY:N', 'PS1:N/-']),
        ('N4', '+24V', ['PS1:+', 'K1[COIL]:A1', 'X1:1']),
        ('N5', '0V', ['PS1:-', 'K1[COIL]:A2', 'X1:2']),
        ('N6', 'PE', ['PS1:G', 'X1:PE']),
        ('N7', 'RUN', ['K1:14', 'X1:3']),
    ]
    wires = [dict(number=f'W{i + 1}', gauge='16', color='BLK', field=False,
                  ends=[dict(kind='pin', device=p.split(':')[0].split('[')[0], func=None, pin=p.rsplit(':', 1)[1], sheet=1, zone='A1')
                        for p in ps[:2]], sheets=[1], zones=['A1'], net=nid) for i, (nid, _, ps) in enumerate(nets)]
    return dict(
        schema='panel-graph/0', source=dict(revision='A'), sheets={'1': 'Power distribution'},
        devices=devices,
        nets=[dict(id=nid, name=name, pins=ps, signals=[name], wires=[f'W{i + 1}'], sheets=[1])
              for i, (nid, name, ps) in enumerate(nets)],
        wires=wires, jumpers=[], cables=[],
        checks=dict(xref_label=[], duplicate_pin_label=[]),
        tag_reconciliation=dict(in_schematic_and_pid=[], schematic_only=[], pid_only=[], note='no P&ID in the sample'),
        inferred_devices=[], bom_designations_not_drawn=[], issues=[],
        datasheet_coverage=[dict(device=t, category=d['category'], part_numbers=d['pn'], docs=['000001'], covered=True)
                            for t, d in devices.items()])


def main():
    pcb = HERE / 'sample-pcb' / 'board-graph'
    write_json(pcb / 'builds.json', pcb_build())
    write_csv(pcb / 'waivers.csv',
              ['waiver_id', 'bundle_id', 'rule', 'subject_key', 'evidence_hash', 'reason', 'waived_by_name', 'waived_at',
               'revoked_at', 'revoked_by_name'],
              [['w-0001', '', 'single_pin_net', 'single_pin_net:net=NC_1', '', 'Address pin left open on purpose',
                'Sample Engineer', CREATED, '', ''],
               ['w-0002', '', 'unconnected_symbol_pins', 'unconnected_symbol_pins:ref=U1', '', 'Revoked waiver: must not apply',
                'Sample Engineer', CREATED, CREATED, 'Sample Engineer']])

    job = HERE / 'sample-panel'
    write_json(job / 'job.json', dict(job_name='Sample panel job', panels={'panel-a': dict(
        schematic='drawings/panel-a.pdf', bom='drawings/panel-a-bom.xlsx', revision='A', safety_relay=None)}))
    deliver = job / '_panel-review' / 'deliver'
    write_json(deliver / 'panel-a_panel_graph.json', panel_graph())
    write_csv(deliver / 'design_checks.csv',
              ['panel', 'severity', 'category', 'check', 'finding', 'basis', 'status', 'device', 'net', 'wire'],
              [['panel-a', 'warning', 'Protection', 'gauge_vs_ocpd', 'Wire W4 (AWG 16) protected at 20 A.', 'UL 508A', 'open', '', 'N4', 'W4'],
               ['panel-a', 'review', 'Safety', 'coil_suppression', 'K1 coil has no suppression.', 'practice', 'open', 'K1', '', ''],
               ['panel-b', 'error', 'Wiring', 'other_panel_rule', 'Belongs to another panel.', '', 'open', '', '', '']])
    write_csv(deliver / 'load_budget.csv',
              ['panel', 'breaker', 'rating_a', 'load_a', 'device', 'amps', 'basis', 'estimate', 'transient'],
              [['panel-a', 'CB1', '2', '1.1', 'PS1', '1.1', 'datasheet', 'no', '']])
    print('wrote', pcb, 'and', job)


if __name__ == '__main__':
    main()
