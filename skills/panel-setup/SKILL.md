---
name: panel-setup
description: Stage 1 of a panel design review. Use when the user says "set up a panel review", "start a review of the panels in this folder", "/panel-setup", or points at a job folder of control-panel drawings. Surveys the connected folder, identifies schematics, BOMs and supporting documents, writes job.json, and lists the parts that need datasheets.
---

# Panel review: setup

Load the `panel-review` skill first if it is not already loaded; its method rules apply here. Scripts are in the `scripts/` folder of the `panel-review` skill.

## Steps

1. **Find the job folder.** Use the folder the user connected. If none is connected, ask them to connect the job folder and stop. If several are connected, **Ask** which one holds the job.

2. **Survey.** List the folder recursively (names, sizes, dates). Identify:
   - panel schematic PDFs (E3.series: large, many sheets, title block with drawing number and revision),
   - panel BOMs: E3 parts-list PDFs (columns Pos., Amount, Ident-No., Description, Supplier, Device) or spreadsheet BOMs (`.xlsx`, `.xlsm`, `.csv`) with a part-number column,
   - Altium PCB projects: `.SchDoc` sheets, usually with a `.PrjPcb`, a `.NET` netlist export and a spreadsheet BOM. Each project is a board (see step 5),
   - field-wiring / interconnect documents, P&IDs, equipment BOM spreadsheets, specs, vendor datasheets already present, older revisions,
   - markup sources: files named redline, markup, marked, comments, RFI, as-built notes; scanned PDFs (pages with no text layer); photos of prints. List extra PDFs to scan for markups in job.json `markup_extra_docs`.
   Open the first page of each candidate PDF (text, not images) to confirm what it is. Write a short survey to `_panel-review/survey.md`: what each file is, which revision is current, anything missing.

3. **Ask: confirm the scope.** One AskUserQuestion with:
   - which schematic + BOM pairs are in scope, and a short name for each panel (e.g. north, south, main),
   - whether sister panels should be compared,
   - the deliverable audience (default: the build engineer on the user's team).
   Offer the pairs you found as options.

4. **Check the CAD format.** The extractor reads E3.series PDFs (blue wire strokes, 9×9 terminal circles, green off-page hexagons; see `references/e3-conventions.md`). Open one sheet and confirm. If the drawings are from another CAD package (AutoCAD Electrical, EPLAN, SEE Electrical), tell the user this version supports E3 only, and offer to continue with the datasheet and manual checks without a graph. Altium PCB projects are different: their `.SchDoc` sheets are read directly as boards (step 5), not as panel schematics.

5. **Write job.json** in the job folder from `templates/job.template.json` (in the `panel-review` skill). Fill: job name, drawing number, panels (schematic, bom, revision, field_wiring if present), equipment_bom and pid if present, compare pairs. Leave the role tags (`safety_relay`, `bus_relay`, `nets`) for the graph stage, which proposes them from the drawing. Set `pages` to the schematic sheets only (layout and nameplate sheets at the end slow the extractor and add noise). Set `title_rect` by finding the sheet-title text box on page 1 (`page.get_text('words')` near the bottom-right title block).
   For each Altium project, add an entry under `boards` (see "Boards" in `references/job-config.md`): `schdoc` (the folder and `*.SchDoc`, or a list of sheets), plus `netlist` and `bom` when the project folder has a `.NET` export and a spreadsheet BOM, and `revision`. Boards get a graph and a BOM for the datasheet workflow only; tell the user that no board checks run.

6. **Parse the BOMs.** Run `scripts/bom_parts.py --job <folder>` (see "Running the scripts" in `panel-review`). It writes `_panel-review/work/parts_needed.csv`, grouped by supplier, with status MISSING / accessory / in library. The BOM reader (`parse_bom`) accepts E3 parts-list PDFs and `.xlsx` / `.xlsm` / `.csv` BOMs; for spreadsheets it finds the header row from the column names listed under "BOM formats" in `references/job-config.md`. If a spreadsheet BOM gives no rows, its headers were not recognised: set `bom_columns` (and `bom_sheet` / `bom_header_row` if needed) for that panel in job.json and re-run. Run `scripts/bom.py <bom file>` to see the parsed rows; note any row marked QTY MISMATCH (designator count differs from quantity) in the survey. If the BOM is in a format `parse_bom` does not recognise, read it manually and write parts_needed.csv by hand. Board parts come from the `.SchDoc` files themselves (`scripts/altium.py`), so boards need no BOM file for this step.

7. **Check what PDF Swallow already has.** For each MISSING part number call `check_bom`. `check_bom` only matches extracted part numbers and file names, not part numbers assigned by hand, so it over-reports missing parts: for every part it reports missing, also call `list_documents` with `part_number`, and with a `filename` fragment (vendor prefix or part number), before counting it as missing. Mark the ones already in the library and record their doc numbers in `datasheets.csv` (columns part_number, doc_number, file, status).

8. **Hand over.** Tell the user, in a few lines: panels in scope, documents found, how many parts need datasheets (by supplier), and that the next stage (`panel-parts`) gathers them. Save the survey and job.json to the job folder.

## Output

- `job.json`, `_panel-review/survey.md`, `_panel-review/work/parts_needed.csv`, `datasheets.csv` (started).
