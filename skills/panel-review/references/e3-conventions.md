# Reading E3.series schematic PDFs

The extractor (`scripts/extract.py`) reads vector content, not images. These conventions were reverse-engineered from E3.series exports; confirm them on sheet 1 of a new job before trusting the graph.

## What the PDF contains

| Element | How it is drawn | How the extractor uses it |
|---|---|---|
| Panel wire | stroke colour pure blue (0,0,1), width ≈0.07, solid | edge between two endpoints |
| Field wire | same blue, dashed [2 8] | edge with `field: true` |
| Wire label | black number (7.2-7.6 pt), "AWG nn", colour word, tick mark across the wire | wire number, gauge, colour |
| Signal (potential) | `#nnn` text, colour 0x4891ff | recorded on the net; **not** used to join nets |
| Off-page reference | green (0x008000) `sheet.rowCOL` in a hexagon, black `DEV:PIN` label beside it | paired by the remote `DEV:PIN` label first, then by sheet/zone |
| Terminal | 9×9 black circle; strip tag (`X4`) left/above; level label (`1B`, `3T`) rotated | terminal pin `X4:3T` |
| Bridge / jumper | thick black line (w ≈2.23) through terminal circles or distribution dots | joins terminals on one strip |
| Device | black graphics; tag text (`CB4`, `K20`, `XV-02`) nearby; pin names at wire ends | device pin `K20:A1` |
| Grid | 18 columns A-R × ~13 rows over a 1470 × 950 pt sheet | zone `4H` for every element |

Breaker ratings are read from text like `4A` nearest each `CBn` tag (within 40 pt).

## Known traps

1. **Signal names are not nets.** E3 lets the same `#nnn` name sit on circuits with no drawn connection. Joining by name merged separate DI inputs and made breakers appear to feed each other. The graph uses drawn connections only and reports `signal_name_collision`; that report is a real drawing finding, because E3's own wire list and terminal plan will join those circuits.
2. **Off-page zone pairing is ambiguous** when two arrows sit in the same zone. The remote `DEV:PIN` label is unambiguous; it is tried first.
3. **Untagged symbols get the nearest tag.** A contact drawn without its own tag (e.g. "ATS FAULT") can be attached to whatever tag text is closest. Check odd device/pin combinations on the rendered sheet.
4. **Duplicate pin names** on one symbol (two pins both called `CCW_Aux_Out`) merge in the graph. They are reported as `duplicate_pin_label`; check the actuator terminal diagram.
5. **Drawing notes** ("accepts 8-1 AWG") are scoped to what they say (incoming connections). Configure them in job.json `terminal_notes` with the pins they apply to.
6. **PTCB double terminals**: `1.1/1.2` and `2.1/2.2` are internally bridged; the checks treat them as one input / output.
7. **Inferred tags**: a PLC channel label like "XV-02 OPENED" can name a field device not otherwise drawn; such devices are marked `inferred`.

## Self-check numbers

- off-page references verified: should be n/n.
- `pin_unresolved`, `wire_dangling`, `offpage_unpaired`: investigate any cluster on one sheet.
- devices drawn but not in the BOM: expected for field devices, cables, the incoming supply.

## Other CAD packages

AutoCAD Electrical, EPLAN and others draw wires, terminals and cross-references differently. This version does not read them. For those jobs, run the datasheet, manual interface and BOM checks without a graph, and say so in the report.
