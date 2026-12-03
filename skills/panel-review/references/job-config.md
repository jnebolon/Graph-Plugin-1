# Job configuration files

All four files live in the job folder root. The scripts read them; the user can edit them. Keep them in the job folder so a later drawing revision can be re-checked with the same facts.

## job.json

```json
{
  "job": "Short job name (used in titles)",
  "drawing": "Drawing number from the title block",
  "cad": "e3",
  "title_rect": [x0, y0, x1, y1],             // PDF points: box holding the sheet title on each page (optional)
  "panels": {
    "<name>": {
      "schematic": "relative/path/panel_rev7.pdf",
      "bom": "relative/path/panel_BOM_rev7.pdf",   // E3 parts-list PDF, or .xlsx / .xlsm / .csv (see "BOM formats")
      "bom_sheet": "Parts",                     // tabular BOM only: sheet to read (name or 0-based index; optional)
      "bom_header_row": 2,                      // tabular BOM only: 1-based row holding the column headers (optional)
      "bom_columns": {"pn": "Order code", "qty": 3},   // tabular BOM only: field -> header text or 0-based column (optional)
      "pages": 19,                              // or a list of sheet numbers; omit for all pages
      "revision": "rev 7 as-built",
      "field_wiring": "relative/path/field_wiring.pdf",   // optional
      "safety_relay": "K10",                    // E-stop safety relay tag (optional)
      "bus_relay": "K25",                       // relay driven by the safety relay that switches AC loads (optional)
      "equipment_systems": ["North"],           // equipment-BOM system names for this panel (optional)
      "pid_systems": ["SYSTEM B"]               // P&ID sheet keys for this panel (optional)
    }
  },
  "compare": [["north", "south"]],             // sister panels to compare by function (optional)
  "equipment_bom": {"file": "...xlsx", "sheet": "Internal - by System", "header_rows": 1,
                    "columns": {"system": 0, "tag": 1, "item": 2, "manufacturer": 3, "model": 4}},
  "pid": {"file": "...pdf", "sheet_regex": "P&ID-(\\d) (NORTH|SOUTH) SYSTEM ([BCD])", "tag_prefixes": ["XV","PIT","FIT"]},
  "datasheet_index": "datasheets.csv",
  "pn_aliases": {"3LD52200TL13": "3LD5220-0TL13"},    // BOM ident -> part number as the library knows it
  "tag_class_alias": {"LS": ["LSH","LS"]},             // tag prefix -> equipment-BOM prefixes
  "nets": {
    "pe_bars": ["X1","X2"], "dc_commons": ["E2","E3"], "ac_neutral_bars": ["E1"], "supply_tag": "SUPPLY",
    "disconnect": "DIS1", "disconnect_load_pins": ["2","6","8"], "disconnect_line_pins": ["1","3","5","7"],   // load pins: load side of the poles carrying LINE conductors only (not a switched neutral); they seed the AC line domain. roles.py proposes them from the drawing; the defaults suit a 4-pole switch with the neutral on 3/4
    "main_breaker": "CB1", "fuse_terminal_a": 0.25
  },
  "colours": {"PE": ["Green-Yellow"], "AC neutral": ["White"], "AC line": ["Black"], "DC 0V": ["WhiteBlue"], "DC +24V": ["Blue"]},
  "terminal_notes": [{"tag": "DIS1", "pins": ["1","3","5","7"], "awg": [8,1], "note": "sheet 1 note: ... ACCEPTS 8-1 AWG"}],
  "panel_fla": 38.68,
  "nameplate": {"voltage": "120 V 1 ph 60 Hz", "fla": 38.68, "sccr_ka": 5},
  "enclosure_cooling_btuh": 1195,
  "ac_fla": {"UV-100": 1.85, "PS1": {"amps": 4.4, "pins": ["L/+"]}},   // FLA printed on the drawing; pins = count only if that pin is fed
  "motor_tag_regex": "^P-",
  "valve_tag_regex": "^XV-\\d",
  "dc_only_tag_regex": "^XV-0\\d",              // devices that must never see AC
  "tag_loads": [                                // field devices not in the panel BOM -> parts.json entry
    {"pattern": "^FM-", "part": "SA4114"},
    {"pattern": "^XV-05$", "panel": "south", "part": "ECP3", "estimate": true, "basis": "no datasheet; assumed like ECP3"}
  ],
  "load_overrides": [{"tag": "A1", "panel": "north", "amps": 0.61, "basis": "..."}],
  "categories": [["^VFD\\d+$", "drive"]],       // extra tag -> category rules, tried before the defaults
  "field_tag_regex": "^[A-Z]{1,4}-\\d",
  "breaker_tag_regex": "CB\\d+",
  "supply_pins": ["A1","+","V+","DC+","p1","2","3","L+","24V"],
  "dc_supply_v": 24.0, "breaker_drop_v": 0.1, "heat_misc_w": 12,
  "powerup_extra": [["E. Functional", "Job-specific step", "Tool"]],
  "manual_findings": "findings_manual.json",
  "markup_extra_docs": ["redlines/site_markup.pdf"],   // more PDFs to scan for markups (optional)
  "style_colours": [[0,0,1],[0,0.5,0]],         // colours that are drawing style, never markup (default: E3 blue wires, green off-page refs)
  "markup_word_regex": "...",                   // override the markup-word pattern (optional)
  "work_dir": "_panel-review/work", "deliver_dir": "_panel-review/deliver"
}
```

Comments above are for this document only; job.json must be plain JSON.

### BOM formats

Every script reads a panel's `bom` through `parse_bom` (`scripts/bom.py`), which picks a reader by file extension and returns the same fields for each: `pos`, `qty`, `pn`, `desc`, `sup`, `designations`.

- **`.pdf`**: an E3.series parts list with columns Pos., Amount, Ident-No., Description, Supplier, Device.
- **`.xlsx`, `.xlsm`, `.csv`**: a table with one row per part. The reader scans the first 20 rows of each sheet for a header row, in sheet order, skipping sheets whose name starts with `__`, and reads the first sheet whose header it recognises. Header names are matched ignoring case, spacing and punctuation:

  | Field | Accepted headers |
  |---|---|
  | `pn` (required) | Manufacturer Part Number, Mfr Part Number, Mfg Part Number, MPN, Part Number, Part No, Ident-No. |
  | `qty` | Quantity, Qty, Amount |
  | `designations` | Designator(s), Reference(s), RefDes, Ref Des, Device |
  | `desc` | Description |
  | `sup` | Manufacturer, Mfr, Mfg, Supplier |
  | `pos` | Item #, Item, Item No, Pos.; when the column is missing or empty, the part's 1-based row number in the BOM |
  | `supplier_pn` (extra) | Supplier Part Number 1, Supplier Part Number |

  A header row needs `pn` plus `qty` or `designations`. Designators are split on commas and spaces, and a leading `!` (a bare-board or not-placed marker) is dropped. Rows with neither a part number nor a designator (blank lines, notes) are skipped. A row whose designator count differs from its quantity is kept and gets `qty_mismatch: true`; `python scripts/bom.py <file>` prints it as QTY MISMATCH.

  When the headers are not recognised, set `bom_columns` on the panel, mapping a field to its header text or 0-based column number. Fields left out still use the list above. Add `bom_sheet` and `bom_header_row` if the reader picks the wrong sheet or row.

Default device categories by tag (build.py): `PLCn` controller, `DIn/DOn/AIn/AOn` I/O module, `CBn` breaker, `Kn` relay, `PSn` supply, `Xn` terminal strip, `En` distribution block, `Fn` fuse, `SPDn`, `DISn`, `SWn` switch, `ETHn` router, `HMIn`, `PBn` pushbutton, `ACn` enclosure AC, `An` module, `ENCn` enclosure, `Cn` cable, `AA-nn` field device. Add `categories` for other schemes.

### Boards (Altium schematics)

A job can also list PCB assemblies drawn in Altium Designer, in a top-level `boards` section beside `panels`. Boards get a graph and a BOM only: no panel checks run on them, and the viewer and build/test pack cover panels only.

```json
"boards": {
  "<name>": {
    "schdoc": {"folder": "relative/path/board", "glob": "*.SchDoc"},   // or a list of .SchDoc files
    "netlist": "relative/path/board/board.NET",   // Altium netlist export, ACCEL ASCII or Protel format (optional cross-check)
    "bom": "relative/path/board/board BOM.xlsx",  // spreadsheet BOM export, read with parse_bom (optional cross-check)
    "revision": "Rev A",                          // optional
    "dni_regex": "\\b(DNI|DNP|DNF|NOT FITTED|NO POP)\\b",  // optional: Comment text that marks a do-not-install part (this is the default)
    "net_scope": "hierarchical"                   // optional: hierarchical | flat | global; default follows Altium's "Automatic" rule
  }
}
```

`scripts/altium.py` (run by the graph stage) reads the `.SchDoc` files and writes `<name>_graph.json` in the panel graph format, `<name>_bom.json` and `<name>_selfcheck.json`.

- **Devices**: one per designator. `category` comes from the designator prefix (R resistor, C capacitor, U ic, J connector …); `pins` are pin numbers, `functions` pin names, `sheets` the sheet file names; `pn`/`bom`/`in_bom` from the board BOM below.
- **Nets**: `pins` as `REF:pin`, `wires` empty, and the net name in `signals` (and `name`). The name is a power port name, else a net label, else a port or sheet-entry name, else `Net<REF>_<pin>` from the first pin in natural order; when several names of one kind meet, the alphabetically first wins. Altium's project options can change its own choice (for example, it does not name nets from ports when port net names are turned off), so names may differ from Altium's export; connectivity does not.
- **Connections** follow Altium's rules: a pin connects at its outer end; a pin joins a wire only at a wire vertex; a wire end or junction on another wire joins it; power ports join across all sheets. How net labels and ports reach other sheets follows the net identifier scope, chosen like Altium's "Automatic" setting: with sheet symbols and entries, *hierarchical* (labels and ports stay on their sheet, and a sheet entry joins the same-named port, ignoring case, in the sheet its symbol names); with ports but no entries, *flat* (same-named ports join across sheets); with neither, *global* (same-named net labels join across sheets). If the project uses a different scope, set `net_scope`. The scope used is recorded in `source.net_scope`. Graphical components are drawings and are left out.
- **BOM** (`parse_bom` row schema plus `supplier_pn`): one line per Manufacturer Part Number parameter, with `desc` from the component description and `sup` from the Manufacturer parameter. A part is left off, and listed in `checks.bom_excluded` with the reason, when its Comment matches `dni_regex`, when its component kind is graphical, net tie (no BOM) or standard (no BOM), or when it has no Manufacturer Part Number. `bom_parts.py` includes board BOMs in `parts_needed.csv`.
- **Cross-checks**: with `netlist` (ACCEL ASCII, Protel 2 or classic Protel format), `checks.netlist_export_mismatch` lists every net of two or more pins whose pin set differs from the export; a netlist the reader cannot parse adds the issue `netlist_format_unrecognised` instead. With `bom`, `checks.bom_export_mismatch` lists every line whose part number, quantity or designators differ. Empty lists mean the exports match the schematic; a difference usually means an export is out of date.
- **Not handled yet**: buses and bus entries, signal harnesses, multichannel (repeated) sheet symbols and hidden pins. Each adds an `issues` entry `unsupported_feature`, and the graph gets `incomplete: true`; its nets may then be missing connections. A sheet entry with no same-named port in its sheet (or whose sheet is not listed in `schdoc`) adds `sheet_entry_unlinked` and also marks the graph incomplete.
- A board and a panel cannot share a name (both would write `<name>_graph.json`).
- `source` names the files and adds `kind: "board"` and `format: "altium-schdoc"`.

## parts.json

```json
{
  "parts": {
    "<BOM ident>": {
      "kind": "breaker|ptcb|psu|relay|safety_relay|io|controller|terminal|disconnect|spd|module|router|switch|hmi|field",
      "doc": "000664 PTCB E1 24DC/1-8A p3: adjustable 1-8 A, ≤10 ms above 2×In",
      "estimate": false,

      "rating_a": 4, "adjustable": [1, 8], "curve": "C", "listing": "UL 489", "sccr_ka": 10,
      "capacity_a": 20, "boost_a": 30, "efficiency": 0.94,
      "coil_vdc": 24, "dc_load_a": 0.05, "contact_a": 15, "motor_rating": false, "min_load_ma": 100,
      "suppression": false, "force_guided": false, "requires": {"781-1C-SKT": 1},
      "reset_pins": ["T1", "S34"],
      "io": "DI|DO|AI|AO", "channels": 16, "mod_ma": 75, "sa_ma": 200, "input_ma": 6,
      "la_per_ch_a": 0.5, "la_module_a": 8, "input_ohm_max": 110, "common_minus": true, "max_load_ohm": 500,
      "max_local_modules": 16, "heat_w": 3.9, "door_mounted": false,
      "awg_range": [26, 12], "line_awg_range": [20, 8], "clamp_points": 2, "fuse_a": 0.25, "dc_feed": false,
      "count_positions": true, "max_conductors": 1,
      "transient": false, "loop": {"wires": 2, "vmin": 20, "ma": 21}
    }
  },
  "patterns": [
    {"regex": "^FAZ-([BCD])(\\d+)-.*NA", "kind": "breaker", "rating_group": 2, "curve_group": 1, "listing": "UL 489", "ac_branch": true, "doc": "..."}
  ]
}
```

- Only the fields a part needs. `awg_range` is [smallest wire, largest wire] as AWG numbers, e.g. [26, 12].
- `patterns` match whole families by regex; captured groups give rating and curve. Exact `parts` entries win over patterns.
- `count_positions`: terminal part used for BOM quantity checks (one per drawn position).
- `transient`: load drawn only while moving (actuators); counted in peak, not steady load.
- `loop`: 2-wire transmitter; the loop budget uses the largest analog `input_ohm_max`.

## datasheets.csv

`part_number, doc_number, file, status` — one row per part number per document. `status` is `in library` or `not uploaded`. A part number may have several documents (datasheet, manual, product data).

## findings_manual.json

```json
{
  "findings": [
    {"panels": "all", "severity": "error", "category": "Field interface", "rule": "run_input_type",
     "device": "P-06",
     "message": "P-06 <model>: the drawing switches +24 V into the pump's RUN terminals, but the control terminal block (doc 000702 p25) has only a STOP input for a dry contact rated 5 V / 2 mA, closed = stop. Wire a dry contact across 6/8 and invert the PLC logic.",
     "status": "open"}
  ]
}
```

- `panels`: `"all"`, a list of panel names, or `["compare"]` for cross-panel items.
- `severity`: error, warning, review, info. `status`: open, fixed, accepted, asked designer.
- Message: what is wrong, where (sheet/zone, tags), why (doc number and page, or code clause), what to do.
