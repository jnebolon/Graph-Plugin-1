# panel-review

A Cowork plugin for checking an industrial control-panel design before it is built. It reads the panel schematic PDFs and BOMs in a job folder on a connected drive, gets every datasheet into PDF Swallow with correct part numbers, builds a wire-by-wire graph of each panel, runs wiring, load, protection, safety and logic checks, and writes a tabbed Claude Doc for the build engineer plus a build/test pack in the job folder.

It reads **Zuken E3.series** schematic PDFs. BOMs can be E3 parts-list PDFs or spreadsheets (`.xlsx`, `.xlsm`, `.csv`). It also builds a connection graph and BOM for PCB assemblies from **Altium** schematic sheets (`.SchDoc`), listed under `boards` in job.json; boards get the graph, the datasheet list and the graph-level design checks (pcb-checks). AutoCAD Electrical is planned. Setup classifies every file in the folder, proposes the panels and boards it finds with the evidence for each, and writes job.json only for the groups you confirm; files no reader handles yet (Visio, AutoCAD, scans) are listed, not skipped.

## What you need

- Claude desktop app with Cowork, and the job folder connected (the folder with the schematic PDFs and BOMs).
- The **PDF Swallow** connector set up in your organization. The plugin does not ship a connector; each organization connects its own.
- Python 3.9+ with `pymupdf` and `openpyxl` on the computer that holds the folder (optional: without it the scripts run in Claude's cloud workspace and the results are copied back).

## Skills

| Skill | Say | Does |
|---|---|---|
| `panel-review` | "review the panel design in this folder" | The method; runs the stages below in order and resumes where a job left off |
| `panel-setup` | "set up a panel review", "set up this PCB bundle" | Classifies every file, proposes panels and boards (including PCB bundles of Altium `.SchDoc` sheets) for you to confirm, writes job.json (or splits a folder of mixed boards and panels into one bundle folder each), lists parts needing datasheets and the next steps |
| `panel-parts` | "get the datasheets", "the datasheets are uploaded" | Checks what PDF Swallow really covers, downloads and verifies missing datasheets, hands them over for upload, fixes PDF Swallow part numbers, builds parts.json |
| `panel-graph` | "build the panel graph" | Extracts the schematics, self-checks, proposes role tags, compares field-wiring documents |
| `panel-checks` | "run the checks", "find logic faults" | Computed checks plus the manual datasheet-interface review, confirmed on the rendered sheets |
| `panel-report` | "write up the review" | Tabbed Claude Doc, build/test pack, design-checks CSV, graph viewer; writes `board-graph/builds.json` and refreshes the board graph viewer |
| `pcb-graph` | "build the board graph for this PCB" | Builds `board-graph/builds.json` for a PCB bundle from its Altium `.SchDoc` sheets (netlist and BOM optional, cross-checked when present), and compares with the last build instead of overwriting it and gets missing datasheets into PDF Swallow the same way as `panel-parts` (graph only) |
| `pcb-checks` | "check this PCB", "run the PCB checks" | Design findings for a PCB board graph: schematic/netlist/BOM disagreements, connectivity, open-drain pull-ups, reset/enable pins, differential pairs, capacitor ratings and protection parts, with existing waivers applied; writes `board-graph/findings.json` and `design_checks.csv` (datasheet rules come later) |
| `board-viewer` | "open the board graph viewer" | One HTML page with every PCB board and panel graph found in a folder (writes a panel job's `board-graph/builds.json` when needed) |

Claude stops and asks at the points that need you: which panels are in scope, uploading datasheets, confirming the role tags (safety relay, PE bars …), reviewing the datasheet facts, and design-intent questions.

## What ends up in the job folder

```
job.json                  panels, drawings, role tags (you can edit)
parts.json                datasheet facts per part number, each with its PDF Swallow doc number
datasheets.csv            part number → PDF Swallow doc number
findings_manual.json      findings from reading manuals and drawings
specs/                    downloaded datasheets + manifest.csv
_panel-review/
  survey.md, README.md
  work/                   intermediate JSON, renders
  deliver/                design_checks.csv, build_test_pack.xlsx, panel_graph_viewer.html, devices/wires/nets CSVs, load_budget.csv
  tools/                  copy of the scripts when they run on your computer
board-graph/builds.json   this job as board graph builds, rewritten by every outputs run (board graph viewer)
```

The supplied drawings are never modified.

## Checks

A markup scan of every job PDF (PDF comments and ink, revision clouds and triangles, pen strokes, scanned pages, markup words, revision blocks), read by Claude and reported even when nothing is found, with questions to you when a mark is illegible. About 60 computed rules (UL 508A wire/protection and SCCR, NEC grounding and ampacity, datasheet load budgets, contact ratings, loop budgets, E-stop coverage, restart on reset, relay contact minimum load, coil suppression, E3 signal-name collisions, sister-panel comparison) plus a manual checklist for field-device interfaces, the safety circuit, comms and nameplate. Full list: `skills/panel-review/references/check-catalogue.md`.

## Scripts

`skills/panel-review/scripts/`, plain Python:

```
run_all.py --job <folder> [graph|checks|outputs|all]
bom_parts.py   roles.py   markups.py   render.py <panel> <sheet> [zone]   regress.py <old.csv> <new.csv>
```

`pcb_graph.py <bundle> [--board <name>]` builds a PCB bundle's board graph from the board in the job.json panel-setup wrote (see the pcb-graph skill); `boardgraph/board_viewer.py <folder>` builds the board graph viewer; `boardgraph/shared_analyses.py <bundle> ...` runs the analyses shared by PCB and panel graphs; `pcb_checks.py <bundle or folder> [--rollup <csv>]` writes the PCB design findings (see the pcb-checks skill).

Stage scripts: graph_build, enrich, validate, markups → checks, dschecks, review, deep, collect → export, viewer, build_pack, board_graph. All read `job.json` / `parts.json` from the job folder (`--job` or `PANEL_JOB`).

## Regression

The first job (two sister panels, 40 sheets) re-run with this packaged version reproduces the original 174 findings by panel, severity and rule (one rule renamed: `loop_budget_lr80` → `loop_budget`). Version 0.2.0 adds 6 markup findings on that job: no markups found, revision blocks read, and both field-wiring documents flagged as referring to the previous schematic revision. Keep that job's `design_checks.csv` as a baseline and run `regress.py` after changing any script.

## Contributing

To change the plugin, add a skill or a check rule, or build your own plugin on its board graphs, start with `CONTRIBUTING.md`. The board graph format (`board-graph/builds.json`) is specified in `docs/board-graph-format.md`.

## Installing in another organization

1. Add this git repo as a plugin marketplace, or build a `.plugin` file with `python tools/package.py`.
2. An Owner of the target organization: Organization settings → Plugins & skills → Add → Upload a plugin (or add the git repo as a marketplace).
3. Connect PDF Swallow in that organization.
4. Nothing in the plugin is tied to a person, email, path or customer.

## Limits

- E3.series schematic PDFs only (vector content; scanned drawings do not work).
- Boards (Altium `.SchDoc`): connectivity, pin names and BOM only. No wiring, load or safety checks, no viewer or build/test pack. Multichannel sheets (one sheet placed several times) are read per channel. Buses, harnesses, Repeat() sheet symbols and hidden pins are not handled yet; a board that uses them is marked `incomplete`. The `.NET` and spreadsheet BOM exports, when given, are cross-checked against the schematic. The `.SchDoc` reader uses `olefile`, which ships inside the plugin (`scripts/olefile`, BSD licence).
- BOMs: E3 parts-list PDFs, or `.xlsx` / `.xlsm` / `.csv` tables whose header names a part-number column (accepted headers and job.json overrides: `skills/panel-review/references/job-config.md`, "BOM formats"). Reading a spreadsheet BOM does not extend the review beyond control panels.
- Device interface checks depend on reading manuals; Claude records them in findings_manual.json and they need the same confirmation as computed findings.
- Values marked estimate in parts.json have no datasheet behind them.
