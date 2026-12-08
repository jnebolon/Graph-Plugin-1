---
name: panel-setup
description: Stage 1 of a panel design review, and the first step for a PCB bundle. Use when the user says "set up a panel review", "start a review of the panels in this folder", "set up this PCB bundle", "/panel-setup", or points at a job folder of control-panel drawings or a PCB bundle (Altium .SchDoc sheets, with an optional netlist, BOM and schematic PDF). Classifies every file in the connected folder, proposes panels and boards for the user to confirm, writes job.json from the confirmed groups, and lists the parts that need datasheets.
---

# Panel review: setup

Load the `panel-review` skill first if it is not already loaded; its method rules apply here. Scripts are in the `scripts/` folder of the `panel-review` skill.

The same steps set up a **PCB bundle**: a folder with a board's Altium `.SchDoc` sheets and, optionally, its `.NET` netlist, BOM and schematic PDF (in `files/` or loose). Intake proposes the board, job.json gets a `boards` entry, and the hand-over points to `panel-parts` for datasheets and then the `pcb-graph` skill for the board graph. For a PCB bundle on the user's computer, run the scripts from `<folder>/_board-viewer/tools/` as the `pcb-graph` skill describes.

## Steps

1. **Find the job folder.** Use the folder the user connected. If none is connected, ask them to connect the job folder and stop. If several are connected, **Ask** which one holds the job.

2. **Run intake.** `python scripts/intake.py --folder <job folder>` (see "Running the scripts" in `panel-review`). It walks the folder (skipping the plugin's own `_panel-review/`, `board-graph/`, `_board-viewer/`, and a `specs/` that holds panel-parts' `manifest.csv`), writes `_panel-review/work/intake.json` (described in `references/job-config.md`, "intake.json") and changes nothing else. For every file it records the kind and the reader that will handle it, or `none yet` and why. It proposes groups: boards from Altium files (project document list, then sheet hierarchy, then netlist and BOM by designator overlap, plus the schematic PDF print when exactly one PDF beside the sheets carries the board number and is not named as a markup) and panels from an E3 schematic PDF paired with a BOM by drawing number or name stem. Every group carries its evidence; a board whose sheets repeat a designator is marked `conflict`. Files that fit no group are listed in `unplaced` with a reason.
   The E3 schematic test is a heuristic (`confidence: low`, with what it saw). Open the first sheet of each "possible E3 schematic PDF" as an image and confirm it: blue wire strokes, 9×9 terminal circles, green off-page hexagons (`references/e3-conventions.md`). Also open any "other PDF" whose name or size suggests a schematic. Note markup sources (files named redline, markup, marked, comments, RFI or as-built notes, image-only PDFs, photos of prints) for `markup_extra_docs`. Write a short survey to `_panel-review/survey.md`: what each file is, which revision is current, anything missing.

3. **Show the proposal.** Tell the user, briefly:
   - each proposed group: suggested name, panel or board, members with their roles, and the evidence lines. For a `conflict` group, say that its sheets repeat designators (list a few) and are probably from more than one board;
   - the unplaced files, with reasons;
   - the files no reader handles yet (Visio, AutoCAD, scans and photos, Altium PCB layouts and libraries). They are listed, not read.
   Say that no graph is built until they confirm.

4. **Ask: confirm the groups.** One AskUserQuestion. Offer "Confirm as proposed" and "Confirm with corrections", with free text for corrections: rename a group, move a file between groups or from unplaced into a group, split a conflict group, drop a group, pick the current revision. In the same question set, ask whether sister panels should be compared, and who the deliverable is for (default: the build engineer on the user's team). A `conflict` group can't be confirmed as it stands; ask how to split it.

5. **Write job.json.** Edit `intake.json` to match the answer: set `"confirmed": true` on each group the user confirmed, change `name`, and move members between groups or from `unplaced`, with roles `project`, `schematic sheet`, `netlist`, `bom`, `schematic pdf` (boards) or `schematic`, `bom` (panels). Then run `python scripts/intake.py --write-job <job folder>`. It writes `boards` and `panels` entries for confirmed groups only, with paths relative to the job folder. When there is no job.json yet it starts from `templates/job.template.json`, or, when every confirmed group is a board (a PCB bundle), from a short boards-only job.json with no panel settings. It refuses when nothing is confirmed, when a confirmed board still repeats a designator, or when job.json already has an entry of that name; pass `--replace` only when the user agreed to overwrite it.
   Then finish each confirmed **panel** by hand:
   - **CAD format.** The extractor reads E3.series PDFs only. If the drawings are from another CAD package (AutoCAD Electrical, EPLAN, SEE Electrical), tell the user this version supports E3 only, and offer to continue with the datasheet and manual checks without a graph.
   - **`pages`**: the schematic sheets only (layout and nameplate sheets at the end slow the extractor and add noise).
   - **`title_rect`**: find the sheet-title text box on page 1 (`page.get_text('words')` near the bottom-right title block).
   - `drawing`, `revision`, `field_wiring`, `equipment_bom`, `pid` and `compare` pairs where they apply. Leave the role tags (`safety_relay`, `bus_relay`, `nets`) for the graph stage, which proposes them from the drawing.
   For each confirmed **board**, check the entry against "Boards" in `references/job-config.md`. A board needs only its `schdoc` list; `netlist`, `bom`, `schematic_pdf` and `project` are used when present. Boards get a board graph (the `pcb-graph` skill, which reads this entry) and the datasheet workflow; no design checks run on boards yet.

6. **Parse the BOMs.** Run `scripts/bom_parts.py --job <folder>` (see "Running the scripts" in `panel-review`). It writes `_panel-review/work/parts_needed.csv`, grouped by supplier, with status MISSING / accessory / in library. The BOM reader (`parse_bom`) accepts E3 parts-list PDFs and `.xlsx` / `.xlsm` / `.csv` BOMs; for spreadsheets it finds the header row from the column names listed under "BOM formats" in `references/job-config.md`. If a spreadsheet BOM gives no rows, its headers were not recognised: set `bom_columns` (and `bom_sheet` / `bom_header_row` if needed) for that panel in job.json and re-run. Run `scripts/bom.py <bom file>` to see the parsed rows; note any row marked QTY MISMATCH (designator count differs from quantity) in the survey. If the BOM is in a format `parse_bom` does not recognise, read it manually and write parts_needed.csv by hand. Board parts come from the `.SchDoc` files themselves (`scripts/altium.py`), so boards need no BOM file for this step.

7. **Check what PDF Swallow already has.** For each MISSING part number call `check_bom`. `check_bom` only matches extracted part numbers and file names, not part numbers assigned by hand, so it over-reports missing parts: for every part it reports missing, also call `list_documents` with `part_number`, and with a `filename` fragment (vendor prefix or part number), before counting it as missing. Mark the ones already in the library and record their doc numbers in `datasheets.csv` (columns part_number, doc_number, file, status).

8. **Hand over.** Tell the user, in a few lines: panels and boards in scope, documents found, how many parts need datasheets (by supplier), and the next steps. Save the survey and job.json to the job folder.
   - Panels: the next stage, `panel-parts`, gathers the datasheets; then `panel-graph`.
   - Boards: `panel-parts` sections A and B gather the datasheets (for boards use `ds_coverage.py --stems`, which marks active parts required and passives, test points, fiducials, holes and the bare board optional; section C, parts.json, is panel-only). Then the `pcb-graph` skill builds the board graph from the job.json entry: `pcb_graph.py <job folder>` (add `--board <name>` when job.json has more than one board).

## Output

- `job.json`, `_panel-review/work/intake.json`, `_panel-review/survey.md`, `_panel-review/work/parts_needed.csv`, `datasheets.csv` (started).
