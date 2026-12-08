---
name: pcb-graph
description: Builds the board graph (board-graph/builds.json) for a PCB bundle from its Altium .SchDoc sheets, netlist and BOM, cross-checks the three, carries the bundle's waivers forward and compares the new build with the last one. Use when the user says "build the board graph for this PCB", "make a new build", "rebuild the PCB graph", "/pcb-graph", or points at a PCB bundle folder (SchDocs, .NET, BOM, schematic PDF).
---

# PCB board graph

Script: `../panel-review/scripts/pcb_graph.py` (Python 3.9+, needs `openpyxl` for `.xlsx` BOMs). It imports `altium.py`, `bom.py` and `olefile/` from the same folder.

A **PCB bundle** is a folder with the board's files in `files/` (or loose in the folder):

| File | Used for |
|---|---|
| `*.SchDoc` (all sheets) | parts, parameters, footprints, pin names, ERC pin types; nets rebuilt to cross-check the netlist |
| `*.NET` (Altium ACCEL ASCII or Protel) | the nets and their members (connectivity of record) |
| BOM `.xlsx` / `.xlsm` / `.csv` | part number, manufacturer, description and BOM line by designator |
| schematic `.PDF` | listed in provenance (hash), not read |

## Steps

1. **Find the bundles.** In the folder the user names (or the connected folder, e.g. `pcbbundles`), a bundle is a folder with `.SchDoc` files and a `.NET`. `board_viewer.py <folder> --list` names the ones that have no board graph yet.

2. **Run on the user's computer.** With `device_bash`, check `python3 -c "import openpyxl"`. Copy the plugin's `skills/panel-review/scripts/` folder into `<folder>/_board-viewer/tools/`, skipping files that are already the same. Then, from the folder:
   ```
   python3 -I _board-viewer/tools/pcb_graph.py "<bundle>"
   ```
   If the computer has no Python or openpyxl, stage the bundle's `files/` and `board-graph/` into the cloud workspace with the same layout, run there, and commit back only the files the script wrote.

3. **What it writes.**
   - No `board-graph/builds.json` yet: writes it, with this build as build 1.
   - `builds.json` exists: **does not touch it.** Writes the new build to `board-graph/plugin_build.json` and a comparison to `board-graph/plugin_build_compare.md` (parts, nets, net membership, pin types, net classes, findings by rule, which waivers still match).
   - Only when the user has read the comparison and says to add it: run again with `--append`. That adds the new build after the last one in `builds.json`; earlier builds stay as they are.
   - It never writes `waivers.csv`, `signoffs.csv`, `proposals.csv`, `net_annotations.csv` or `revision_attestations.csv`.

4. **Read the result.** The first line gives parts, nets, pins and findings by severity, and `complete`/`incomplete`. Then read the comparison (when there is one) and tell the user in plain language:
   - whether connectivity is identical to the last build (it should be unless the drawings changed);
   - findings that are new or gone, and why (datasheet rules are not computed here, see below);
   - waivers that matched the last build but no longer match a finding, and error/warning findings with no waiver.

5. **Refresh the viewer** with the board-viewer skill. After `--append` (or for a new bundle) the viewer shows the new build; `plugin_build.json` can also be opened with the viewer's **Load builds.json** button.

## Cross-checks it runs

| Rule | Severity | Meaning |
|---|---|---|
| `netlist_schdoc_mismatch` | error | a net's pins differ between the netlist and the SchDoc sheets |
| `netlist_part_not_in_schdoc` | error | a netlist designator is on no sheet |
| `bom_designator_not_in_schematic` | warning | the BOM lists a designator that is not drawn |
| `bom_part_number_differs` | warning | BOM part number differs from the part's Manufacturer Part Number |
| `bom_quantity_mismatch` | warning | quantity differs from the designator count on a BOM line |
| `bom_lists_dnp_part` | warning | a part marked DNI/DNP on the schematic is on the BOM |
| `bom_omission` | info | a fitted part has no BOM line (test points, fiducials, holes and the bare board are exempt) |
| `schdoc_unsupported_feature`, `schdoc_sheet_entry_unlinked` | warning | buses, harnesses, multichannel or hidden pins: the SchDoc cross-check may be partial |
| `preflight_ref_unannotated` | info | `?`/`TBD` designators |

Schematic checks: `single_pin_net`, `single_live_pin_net`, `component_pins_single_net` (or `component_across_pcb_inductor` on an engineer-confirmed PCB coil), `unconnected_symbol_pins`, `inconsistent_pin_type_across_instances`, `power_pin_on_unclassified_net`, `open_drain_no_pullup` / `open_drain_pullup_offboard`, `net_annotation_stale`.

Not computed here (datasheet- or model-based): `pin_name_differs_from_datasheet`, `supply_near_abs_max`, `setting_resistor_missing`, `control_pin_only_external`, part-library models, SPICE. Say so when a comparison shows them as "only in old".

## Waivers and sign-offs

- Findings carry `subject_key` (`<rule>:ref=R5`, `<rule>:net=NetJ9_2`, `<rule>:pin=2;lib_ref=X`) in the same form as the bundle's existing waivers, so waivers carry over by subject key; the viewer and `shared_analyses.py` match on evidence hash **or** subject key. Evidence hashes are this script's own (sha256 of rule, subject and inputs), so a waiver made on an older build matches by subject key.
- A waiver whose finding no longer appears is reported in the comparison, not deleted.
- Sign-offs are per build and are not carried to a new build.

## Rules

- Never overwrite or rewrite an existing `builds.json` without the user's go-ahead; `--append` is the only way the script changes it.
- Do not edit the bundle's drawings, BOM, netlist or the CSV records listed above.
- Keep the plugin org-neutral: no customer names in anything under `skills/`.
