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
    "schematic_pdf": "relative/path/board/board.PDF",  // optional: the schematic PDF print, recorded in the board graph's provenance, not read
    "project": "relative/path/board/board.PrjPcb",     // optional: the Altium project, recorded the same way
    "revision": "Rev A",                          // optional
    "dni_regex": "\\b(DNI|DNP|DNF|NOT FITTED|NO POP)\\b",  // optional: Comment text that marks a do-not-install part (this is the default)
    "net_scope": "hierarchical",                  // optional: hierarchical | flat | global; default follows Altium's "Automatic" rule
    "pcbdoc": "relative/path/board/board.PcbDoc",  // optional: the layout; default the one .PcbDoc beside "project"
    "drc": "relative/path/Design Rule Check - board.drc"  // optional: Altium DRC report; default the newest "Design Rule Check*" .drc/.html under the project folder
  }
}
```

`intake.py --write-job` (panel-setup) writes this entry from a confirmed board group, with `schdoc` as a list. For a PCB bundle (every confirmed group a board) a new job.json is a short boards-only file: `job`, `cad: "altium"`, empty `panels`, `boards`, `datasheet_index`, `pn_aliases`. The `pcb-graph` skill's `pcb_graph.py <job folder> [--board <name>]` builds the board graph (board-graph/builds.json) from the entry.

`scripts/altium.py` (run by the graph stage) reads the `.SchDoc` files and writes `<name>_graph.json` in the panel graph format, `<name>_bom.json` and `<name>_selfcheck.json`.

- **Devices**: one per designator. `category` comes from the designator prefix (R resistor, C capacitor, U ic, J connector …); `pins` are pin numbers, `functions` pin names, `sheets` the sheet file names; `pn`/`bom`/`in_bom` from the board BOM below.
- **Nets**: `pins` as `REF:pin`, `wires` empty, and the net name in `signals` (and `name`). The name is a power port name, else a net label, else a port or sheet-entry name, else `Net<REF>_<pin>` from the first pin in natural order; when several names of one kind meet, the alphabetically first wins. Altium's project options can change its own choice (for example, it does not name nets from ports when port net names are turned off), so names may differ from Altium's export; connectivity does not.
- **Connections** follow Altium's rules: a pin connects at its outer end; a pin joins a wire only at a wire vertex; a wire end or junction on another wire joins it; power ports join across all sheets. How net labels and ports reach other sheets follows the net identifier scope, chosen like Altium's "Automatic" setting: with sheet symbols and entries, *hierarchical* (labels and ports stay on their sheet, and a sheet entry joins the same-named port, ignoring case, in the sheet its symbol names); with ports but no entries, *flat* (same-named ports join across sheets); with neither, *global* (same-named net labels join across sheets). If the project uses a different scope, set `net_scope`. The scope used is recorded in `source.net_scope`. A net label joins the same-named power port on its own sheet in every scope, as Altium does (a `GND` label next to `GND` power ports is ground). In global scope it joins one on any sheet. A label named like a power port with no such port on its sheet stays a separate net and adds the issue `label_named_like_power_port`; check that net in the layout. For a PCB build with a netlist and no `net_scope`, `pcb_graph.py` tries the other scopes when the netlist disagrees with the Automatic choice and keeps the one that matches best, saying so (`sources.versions.net_scope_note`); write that scope into `net_scope` so a build without the netlist uses it too. Graphical components are drawings and are left out.
- **BOM** (`parse_bom` row schema plus `supplier_pn`): one line per Manufacturer Part Number parameter, with `desc` from the component description and `sup` from the Manufacturer parameter. A part is left off, and listed in `checks.bom_excluded` with the reason, when its Comment matches `dni_regex`, when its component kind is graphical, net tie (no BOM) or standard (no BOM), or when it has no Manufacturer Part Number. `bom_parts.py` includes board BOMs in `parts_needed.csv`.
- **Cross-checks**: with `netlist` (ACCEL ASCII, Protel 2 or classic Protel format), `checks.netlist_export_mismatch` lists every net of two or more pins whose pin set differs from the export; a netlist the reader cannot parse adds the issue `netlist_format_unrecognised` instead. With `bom`, `checks.bom_export_mismatch` lists every line whose part number, quantity or designators differ. Empty lists mean the exports match the schematic; a difference usually means an export is out of date.
- **Multichannel sheets**: a sheet placed by two or more sheet symbols is read once per symbol (a channel), in the natural order of the symbols' names; each channel's parts get the `.PrjPcb` channel designator format (default `$Component$ChannelAlpha`: C1 becomes C1A, C1B ...), and its labels and ports stay in that channel.
- **Not handled yet**: buses and bus entries, signal harnesses, Repeat() sheet symbols, a repeated sheet that itself places sheets, and hidden pins. Each adds an `issues` entry `unsupported_feature`, and the graph gets `incomplete: true`; its nets may then be missing connections. A sheet entry with no same-named port in its sheet (or whose sheet is not listed in `schdoc`) adds `sheet_entry_unlinked` and also marks the graph incomplete.
- A board and a panel cannot share a name (both would write `<name>_graph.json`).
- `source` names the files and adds `kind: "board"` and `format: "altium-schdoc"`.

## intake.json

`scripts/intake.py --folder <job>` writes `_panel-review/work/intake.json`: what every file in the job folder is, and the panels and boards it proposes. It changes nothing else in the folder and skips the plugin's own folders: `_panel-review/`, `board-graph/`, `_board-viewer/`, and a `specs/` that holds panel-parts' `manifest.csv`. A board's schematic PDF print joins its group (role `schematic pdf`) when exactly one PDF beside the sheets has the board number, or its first two hyphen segments, in its name and is not named as a markup. Re-running it overwrites the file, including any edits.

```json
{
  "schema": "panel-review-intake/1",
  "folder": "<absolute path of the job folder>",
  "groups": [
    {
      "name": "ctrl-board",                     // suggested: short, lowercase, unique; becomes the job.json key
      "kind": "board",                          // board | panel
      "status": "ok",                           // ok | conflict (designators repeated across the group's sheets)
      "confirmed": false,                       // set to true only after the user confirms the group
      "members": [{"path": "boards/top.SchDoc", "role": "schematic sheet"}],
      "evidence": ["sheet hierarchy: top sheet Top Sheet.SchDoc reaches ..."],
      "clashes": {"C1": ["a.SchDoc", "b.SchDoc"]},  // only when status is conflict
      "revision": "A"
    }
  ],
  "unplaced": [{"path": "x.SchDoc", "reason": "..."}],   // a missing child sheet has "missing" (the name its parent uses) instead of "path"
  "unsupported": [{"path": "wiring.vsdx", "kind": "Visio drawing", "reader": "none yet: no Visio reader"}],
  "files": [{"path": "...", "size": 1234, "kind": "...", "reader": "..."}]
}
```

**Kinds and readers.** Each file gets a `kind` and a `reader`: the script that reads it, `none: ...` for reference documents the plugin does not need to read, or `none yet: <reason>` for a format no reader handles yet (those are also listed in `unsupported`).

| Kind | Test | Reader |
|---|---|---|
| Altium schematic sheet | `.SchDoc` | altium.py (as a board sheet) |
| Altium project | `.PrjPcb` | intake.py (its document list groups the sheets) |
| Altium netlist | `.NET` that altium.py's netlist reader parses | altium.py (netlist cross-check) |
| Altium PCB layout, libraries, output job, draftsman | `.PcbDoc`, `.SchLib`, `.PcbLib`, `.OutJob`, `.PCBDwf` … | none yet |
| BOM | `.xlsx`, `.xlsm`, `.csv` that `parse_bom` reads with rows | bom.py (parse_bom) |
| E3 parts-list PDF | page 1 has the Pos. / Amount / Ident-No. header and `parse_bom` reads rows | bom.py (parse_bom) |
| possible E3 schematic PDF | `confidence: low`; `saw` lists the signs: E3 or Zuken as the PDF creator, or blue strokes and 9×9 shapes on page 1; at least 2 pages | graph_build.py, once Claude confirms it on a rendered page |
| image-only PDF | no text on the first two pages | none yet (scan or hand-drawn) |
| other PDF | anything else; `note` flags Altium prints, markup-like names and datasheet-like documents | none: reference document |
| spreadsheet or CSV (not a BOM) | no BOM header row found | none |
| Visio drawing, AutoCAD drawing | `.vsd(x)`, `.dwg`, `.dxf` | none yet |
| image | `.png`, `.jpg`, `.tif` … | none yet (scan or hand-drawn) |
| panel-review job file, other | job.json, parts.json …; everything else | the plugin scripts; none |

**Board grouping**, strongest signal first. Each step's finding is written to `evidence`.
1. A `.PrjPcb` claims the `.SchDoc` files listed in its `[DocumentN]` sections. A sheet listed by two projects is unplaced.
2. The remaining sheets are grouped by hierarchy: a sheet no other sheet names is a top sheet, and its group is every sheet its sheet symbols reach. A child is looked for only in its parent's folder (a same-named sheet elsewhere may belong to another board). A sheet reached from two top sheets is unplaced, and so are a child file that a sheet symbol names but the folder lacks, and sheets whose links form a loop with no top sheet.
3. A `.NET` joins the project its header's `ProjectName` names; else the board whose designators it overlaps best (Jaccard overlap at least 0.6, and 0.2 ahead of the next board). Sheets that no hierarchy joined become a flat board around the netlist that holds at least 90% of their designators. A sheet whose designators are in two netlists is unplaced. One whose designators are in a board's netlist but which no sheet of that board names is unplaced as a possibly renamed child.
4. Sheets still left in a folder that holds no other board are proposed together, with evidence saying the folder is the only link. A single leftover sheet with ports is unplaced as a possible child whose parent is missing.
5. A BOM joins the board it overlaps best by designators, with the same thresholds. The `P/N:` and `Revision:` cells above its header row are quoted as evidence, and the revision is used for the board.
6. Every board is checked for designators repeated across its sheets. The only allowed repeat is a multi-part component with each part on one sheet (U1 part A here, part B there). A repeat marks the board `conflict`.

**Panel grouping.** A possible E3 schematic PDF and a BOM not taken by a board pair when they share a drawing number (in the file names or on page 1) or the same file-name stem once words such as BOM, parts list and schematic are removed. A schematic or BOM with no match, or with more than one, is left unplaced.

**`intake.py --write-job <job>`** reads intake.json and adds a job.json entry for each group with `"confirmed": true`: a `boards` entry (`schdoc` as a list of sheets, `netlist`, `bom`, `schematic_pdf`, `project`, `revision`) or a `panels` entry (`schematic`, `bom`, `revision`), with paths relative to the job folder. A new job.json starts from `templates/job.template.json`, or is the short boards-only file above when every confirmed group is a board. It prints a `warning:` (and still writes) when a new entry reads the same schematic or sheets as an existing entry under another name.

**`intake.py --split <job> [--dest <parent>]`** is for a folder holding more than one board, or boards beside panels (the survey summary says `mixed folder:`), whose results would otherwise share one `board-graph/builds.json`. For each confirmed group it copies the member files into `<dest>/<name>/` (board files under `files/`; default `<job>/_bundles/`), and for a panel also its `supporting` files (the panel's drawings and supporting files keep their layout below the folder they share, so `job/files/x.pdf` and `job/where-used/y.csv` become `files/x.pdf` and `where-used/y.csv`), writes that folder's `_panel-review/work/intake.json` (the one group, confirmed, with `split_from`) and runs `--write-job` there. Originals are only read. It refuses, copying nothing, when a target folder exists, a group is still `conflict`, or two of a group's files would land on the same name.

A panel group's **`supporting`** list (survey) holds the job's other documents that go with it on a split: files that are not a group member or an unplaced E3 schematic (an unplaced BOM, such as an equipment list, does count), not Altium files, not `job.json` or a PCB bundle's members list (`members.csv`, or any CSV whose header starts `filename,role`), and whose name carries no board's number. Each goes to the panels nearest to it in the folder tree; a file nearer to a board's files is left out, and so is one in a folder above both a board's and a panel's files. A name that holds a word only some panel names have (north, south) sends the file to those panels only; otherwise it goes to every nearest panel. Edit the list before `--split` to correct it. `--write-job` fills a panel's `field_wiring` when exactly one supporting PDF is named field wiring or field device wiring. The survey skips `_bundles/`, and the board viewer does not list a split folder as a bundle to build. It refuses, and writes nothing, when no group is confirmed, when a confirmed board's sheets repeat a designator, when a member file is missing, or when job.json already has a panel or board of that name (unless `--replace`). Panel settings such as `pages` and `title_rect` are added afterwards (panel-setup step 5).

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

`part_number, doc_number, file, status` (optional `doc_id`: the library's document id) — one row per part number per document. `status` is `in library` or `not uploaded`. A part number may have several documents (datasheet, manual, product data). The board graph viewer reads it too: it matches `part_number` to each component's part number (ignoring case, spaces and hyphens, and through `pn_aliases`) and links `file` when it is in the job's `specs/` folder.

## Datasheet coverage (ds_coverage.py)

`scripts/ds_coverage.py` reads every panel and board BOM, plus two files Claude saves from PDF Swallow in the work folder, and writes `_panel-review/work/datasheet_status.csv`.

- **`check_bom.json`**: `check_bom`'s reply as returned, or a list of replies: `{"results": [{"ipn", "found", "documents": [{"doc_id", "filename", "part_number"}], "match_method"}]}`. When several replies name a part, a found result wins over a missing one. A hand-written summary is also read: `{"found": {"<match_method>": [part numbers] or {part number: "<doc number> <file>, primary <part number>"}}, "missing": [...]}`. Parts under `part_number_exact` are taken as matched on the document's primary part number. Prefer saving the replies as returned.
- **`list_documents.json`** (optional): `{"<part number>": ["<list_documents reply text>", ...]}` for parts check_bom reported missing. Lines of the form `[000123] file.pdf — <primary part#> | 12p | complete` are read.

`datasheet_status.csv` has these columns:

| Column | Meaning |
|---|---|
| `part_number`, `manufacturer`, `supplier_pn`, `designators`, `used_in` | From the BOMs. |
| `need` | `required` or `optional` (below). |
| `library` | `covered`: a document's own primary part number equals the BOM part number, ignoring case, spaces and hyphens. `check`: matched some other way; confirm by the rules in `references/datasheets.md`. `missing`: no document. `unchecked`: not in check_bom.json. |
| `doc_numbers`, `files`, `match_method`, `library_primary` | The matched documents, how they were matched, and their primary part numbers. |

**Which board parts need a datasheet.** Every panel part is required. A board part is optional when every one of its designator prefixes (the leading letters, so `R12` → `R`) is an optional prefix and none is a required one. Override the prefixes in job.json:

```json
"datasheet_need": {
  "board_optional_prefixes": ["R", "C", "FB", "TP", "FID", "MH", "H", "PCB"],   // these are the defaults
  "board_required_prefixes": []                                              // always required, even if listed above
}
```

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
