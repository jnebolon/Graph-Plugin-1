---
name: pcb-graph
description: Builds the board graph (board-graph/builds.json) for a PCB bundle from its Altium .SchDoc sheets (netlist and BOM optional, cross-checked when present), and compares the new build with the last one. Also gets missing datasheets into PDF Swallow the way panel-parts does. Graph only; design findings are the pcb-checks skill. Use when the user says "build the board graph for this PCB", "make a new build", "rebuild the PCB graph", "/pcb-graph", or points at a PCB bundle folder (SchDocs, .NET, BOM, schematic PDF).
---

# PCB board graph

Script: `../panel-review/scripts/pcb_graph.py` (Python 3.9+, needs `openpyxl` for `.xlsx` BOMs). It imports `altium.py`, `bom.py` and `olefile/` from the same folder.

A **PCB bundle** is a folder with the board's files in `files/` (or loose in the folder). Only the `.SchDoc` sheets are required; the netlist and BOM are optional and, when present, are cross-checked against the sheets.

Set the bundle up with the `panel-setup` skill first. It proposes the board from the files, the user confirms it, and it writes `job.json` with a `boards` entry (sheets, netlist, BOM, schematic PDF, project). `pcb_graph.py` builds from that entry. With more than one board in job.json, pick one with `--board <name>`. A bundle with no job.json still builds from the files in `files/` by extension, as before. When one folder holds several boards' files (or boards and panels) mixed together, panel-setup's `--split` copies each board into its own bundle folder under `_bundles/` first; build each of those.

| File | Used for |
|---|---|
| `*.SchDoc` (all sheets, required) | parts, parameters, footprints, pin names, ERC pin types; the nets when there is no netlist |
| `*.NET` (optional; Altium ACCEL ASCII or Protel) | the nets and their members (connectivity of record), cross-checked net by net against the sheets |
| BOM `.xlsx` / `.xlsm` / `.csv` (optional) | part number, manufacturer, description and BOM line by designator, cross-checked against the sheets; without it these come from the sheets' Manufacturer Part Number / Manufacturer parameters |
| schematic `.PDF` (optional) | listed in provenance (hash), not read |

Without a netlist, nets are named the way Altium names them (power port, net label, port, sheet entry; a tier with two different names falls back to `Net<REF>_<pin>`), and a pin with only a wire stub on it is a single-pin net. Some netlist exports leave single-pin nets out, so a SchDoc-only build can have a few more nets than a netlist build of the same board. The checks a missing file would have run are listed in `graph.cross_checks.skipped`; say so in the hand-over.

## Steps

1. **Find the bundles.** In the folder the user names (or the connected folder, e.g. `pcbbundles`), a bundle is a folder with `.SchDoc` files (a `.NET` and BOM are optional). `board_viewer.py <folder> --list` names the ones that have no board graph yet. A bundle with no `job.json` goes through `panel-setup` first (intake, the user confirms the board, `--write-job`); then gather datasheets (step 5) before or after the build.

2. **Run on the user's computer.** With `device_bash`, check `python3 -c "import openpyxl"`. Copy the plugin's `skills/panel-review/scripts/` folder into `<folder>/_board-viewer/tools/`, skipping files that are already the same. Then, from the folder:
   ```
   python3 -I _board-viewer/tools/pcb_graph.py "<bundle>" [--board <name>]
   ```
   The board's name in a new builds.json is its job.json name. When builds.json already exists, the new build follows the latest build of the same board: matched by name, or, when job.json has one board and builds.json holds one board under another name, that board (and its name is kept).
   If the computer has no Python or openpyxl, stage the bundle's `files/` and `board-graph/` into the cloud workspace with the same layout, run there, and commit back only the files the script wrote.

3. **What it writes.**
   - No `board-graph/builds.json` yet: writes it, with this build as build 1.
   - `builds.json` exists: **does not touch it.** Writes the new build to `board-graph/plugin_build.json` and a comparison to `board-graph/plugin_build_compare.md` (parts, nets, net membership, pin names and types, net classes, cross-checks).
   - Only when the user has read the comparison and says to add it: run again with `--append`. That adds the new build after the last one in `builds.json`; earlier builds stay as they are.
   - It never writes `waivers.csv`, `signoffs.csv`, `proposals.csv`, `net_annotations.csv` or `revision_attestations.csv`.

4. **Read the result.** The first line gives parts, nets, pins, cross-check items by severity, and `complete`/`incomplete`. A second line `net scope <x>: the netlist matches the sheets best with it …` means the project sets a net identifier scope other than Altium's Automatic choice (a project option the bundle does not carry): tell the user, and add `"net_scope": "<x>"` to the board in job.json so later builds, and builds without the netlist, use it. Then read the comparison (when there is one) and tell the user in plain language whether connectivity is identical to the last build (it should be unless the drawings changed) and what the cross-checks found.

   The build's `erc.findings` is empty: design findings come from the `pcb-checks` skill, which writes them to `board-graph/findings.json` beside the build. Do not append a build to a bundle whose latest build has findings and waivers the user still relies on without saying that the viewer will show none for the new build until pcb-checks has run on it.

5. **Datasheets (same as panel-parts, section A).** The `job.json` panel-setup wrote lets the panel-parts scripts run on the bundle unchanged (`--job-json` is gone; it stops with a pointer to panel-setup). Follow the `panel-parts` skill, section A, with `--job "<bundle>"`: `bom_parts.py` for the part list, `check_bom` and `list_documents` saved to `<bundle>/_panel-review/work/`, `ds_coverage.py --stems` (active parts required; resistors, capacitors, ferrites, test points, fiducials, holes and the bare board optional), confirm `check` rows, download the `required` + `missing` parts into `<bundle>/specs/` with `specs/manifest.csv`, run `ds_verify.py --manifest`, and hand over for upload to PDF Swallow. After the user says the uploads are processed, fix part numbers as in panel-parts section B. Section C (parts.json) is panel-only; skip it.

6. **Refresh the viewer** with the board-viewer skill. After `--append` (or for a new bundle) the viewer shows the new build; `plugin_build.json` can also be opened with the viewer's **Load builds.json** button.

## Cross-checks (graph.cross_checks)

Recorded when the graph is built, so you know the three sources agree. The `pcb-checks` skill turns them into design findings.

| Rule | Severity | Meaning |
|---|---|---|
| `netlist_schdoc_mismatch` | error (netlist present) | a net's pins differ between the netlist and the SchDoc sheets (build marked incomplete) |
| `netlist_part_not_in_schdoc` | error (netlist present) | a netlist designator is on no sheet (build marked incomplete) |
| `bom_designator_not_in_schematic` | warning | the BOM lists a designator that is not drawn |
| `bom_part_number_differs` | warning | BOM part number differs from the part's Manufacturer Part Number |
| `bom_quantity_mismatch` | warning | quantity differs from the designator count on a BOM line |
| `bom_lists_dnp_part` | warning | a part marked DNI/DNP on the schematic is on the BOM |
| `dnp_comment_hidden` | info | a hidden Comment says DNI/DNP but the printed schematic shows a part: read as fitted, confirm with the designer |
| `bom_omission` | info | a fitted part has no BOM line (test points, fiducials, holes and the bare board are exempt) |
| `net_annotation_stale` | warning | a confirmed PCB-coil annotation no longer matches any net |
| `schdoc_unsupported_feature`, `schdoc_sheet_entry_unlinked` | warning | buses, harnesses, Repeat() sheet symbols or hidden pins: the SchDoc cross-check may be partial |
| `preflight_ref_unannotated` | info | `?`/`TBD` designators |

## Rules

- Never overwrite or rewrite an existing `builds.json` without the user's go-ahead; `--append` is the only way the script changes it.
- Waivers, sign-offs and design findings are outside this skill; it only reads `net_annotations.csv`.
- Setup and the datasheet step add `job.json`, `_panel-review/` and `specs/` to the bundle; nothing else in the bundle changes. Uploading to PDF Swallow is the user's step, as in panel-parts.
- Do not edit the bundle's drawings, BOM, netlist or the CSV records listed above.
- Keep the plugin org-neutral: no customer names in anything under `skills/`.
