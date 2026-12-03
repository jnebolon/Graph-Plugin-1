# Changelog

## 0.4.0 — 2026-12-02
Board graphs from Altium schematics.
- altium.py (new): reads a board's Altium `.SchDoc` sheets and writes `<board>_graph.json` in the panel graph format (devices by designator with pins, pin names and BOM data; nets as `REF:pin` sets named from power ports, net labels, ports or Altium-style defaults; no wires), `<board>_bom.json` in `parse_bom`'s row schema, and a self-check. Do-not-install parts (Comment text, overridable with `dni_regex`) and no-BOM component kinds are left off the BOM and listed with the reason.
- Net identifier scope follows Altium's "Automatic" rule (hierarchical, flat or global), overridable with `net_scope`; coordinates are compared as exact integers.
- Cross-checks: when a board names its `.NET` export (ACCEL ASCII, Protel 2 or classic Protel) or spreadsheet BOM, every net or BOM line that differs from the schematic is listed (`netlist_export_mismatch`, `bom_export_mismatch`).
- Buses, harnesses, multichannel sheets and hidden pins are reported as `unsupported_feature` issues and mark the graph `incomplete`, instead of being joined wrongly.
- job.json: a `boards` section beside `panels`. Panel checks, the viewer and the build/test pack cover panels only; `bom_parts.py` includes board parts in `parts_needed.csv`.
- run_all.py: the graph stage runs altium.py (nothing to do when there are no boards).
- A job with boards and no panels runs end to end: markups.py and cfg.py accept a job.json without `panels`, and build_pack.py skips when there are no panels. A name used for both a panel and a board is refused.
- olefile 0.47 (BSD licence) is vendored in `scripts/olefile`, so reading `.SchDoc` files needs no extra install.
- Docs: boards in job-config.md, panel-setup, panel-graph and README.

## 0.3.1 — 2026-12-02
Windows-native Python no longer crashes on non-ASCII text.
- run_all.py: child scripts run with `PYTHONUTF8=1` and `PYTHONIOENCODING=utf-8`, and their output is read as UTF-8. Previously a check message containing ≤, − or Ω made the stage fail on a cp1252 console. run_all's own output replaces characters the console cannot show instead of failing.
- export.py: CSVs are written as UTF-8 with a BOM (`utf-8-sig`, so Excel shows the symbols), and the graph JSON as UTF-8. Previously a ≈ in a description stopped the outputs stage.
- tools/package.py: reads plugin.json as UTF-8.

## 0.3.0 — 2026-12-02
Spreadsheet BOMs.
- bom.py: `parse_bom` picks a reader by file type. `.pdf` uses the E3 parts-list reader, unchanged. `.xlsx`, `.xlsm` and `.csv` use a new tabular reader that finds the header row by column aliases (Manufacturer Part Number / MPN / Ident-No., Quantity / Qty, Designator / RefDes / Device, …), skips `__*` sheets, blank and notes rows, splits designators on commas and spaces, drops a leading `!`, keeps the supplier part number as `supplier_pn`, and flags rows whose designator count differs from the quantity (`qty_mismatch`). All readers return the same row fields, so no downstream script changed its use of the rows. `pymupdf` is loaded only for PDF BOMs, so spreadsheet BOMs read without it.
- graph_build.py: the "no rows parsed" message names the accepted BOM formats and the `bom_columns` override instead of only the E3 columns.
- job.json: optional per-panel `bom_columns`, `bom_sheet` and `bom_header_row` override the detection.
- `bom.py <file>` prints the parsed rows of any supported BOM.
- Docs: BOM formats in job-config.md, panel-setup survey and BOM step, README.

## 0.2.1 — 2026-11-30
Fixes from the first full setup-to-report test drive.
- deep.py: removed a backslash inside an f-string expression that is a SyntaxError before Python 3.12 (the checks stage failed on 3.10).
- markups.py: detects revision clouds drawn as many separate scallop paths (Bluebeam/CAD P&IDs); on the reference job it finds the two clouds it missed, with no new false hits on schematics or BOMs.
- Images (renders, markup crops, contact sheets) are written in place, so re-running a stage works in a connected folder without delete permission.
- Setup/parts skills: confirm "missing" datasheets with list_documents, because check_bom ignores part numbers assigned by hand.
- Docs: meaning of disconnect_load_pins (line poles only); corrected the EHE STOP-input page in the job-config example; Python version check; lessons from the second job.

## 0.2.0 — 2026-11-24
- Markup scan of every job PDF (annotations, revision clouds and triangles, pen strokes, off-palette colour, scanned pages, hidden layers, markup words, revision blocks); always reported, including "none found".
- Hard-coded job data moved to job.json / parts.json; job-specific prose findings moved to findings_manual.json.
- Loads keyed by part number (fixes a relay on one panel taking another panel's safety-relay load).
- Regression: first reference job reproduces all 174 original findings; 180 with the markup scan.
