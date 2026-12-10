---
name: pcb-checks
description: Design findings for PCB board graphs. Use when the user says "check this PCB", "find design issues on the board", "run the PCB checks", "/pcb-checks", or after the pcb-graph skill has built a bundle's board-graph/builds.json. Turns the build's schematic/netlist/BOM cross-checks into findings and runs the hookup rules on the graph (connectivity, open-drain pull-ups, reset/enable pins, differential pairs, capacitor ratings, protection parts), checks the schematic reading and the Altium DRC report against the board's .PcbDoc, applies existing waivers, writes board-graph/findings.json and design_checks.csv, and refreshes the board viewer.
---

# PCB checks

Script: `../panel-review/scripts/pcb_checks.py` (Python 3.9+, standard library only; the layout checks use `altium_pcb.py` and `olefile/` from the same folder). It reads the latest build of each board in `board-graph/builds.json`; build the graph first with the `pcb-graph` skill.

This is Phase 1 of the PCB findings: rules computed from the graph alone. Datasheet rules (supply limits, how control pins must be tied, required pins and setting resistors, pin names) are not computed yet; a build written before this rule set keeps its own findings for those rules, marked `source: build`.

## Steps

1. **Find the bundles.** The folder the user names, or the connected folder that holds the bundles. The script searches up to three levels down for `board-graph/builds.json` and skips panel builds.

2. **Run on the user's computer.** Copy the plugin's `skills/panel-review/scripts/` folder into `<folder>/_board-viewer/tools/` as the pcb-graph skill does (skip files that are already the same). Then, from the folder:
   ```
   python3 -I _board-viewer/tools/pcb_checks.py "<bundle or folder>" [--rollup <file.csv>]
   ```
   One line per board: build, completeness, findings, open errors/warnings/info, waived. `--rollup` writes one CSV with every board's findings.

3. **What it writes**, per bundle, and nothing else:
   - `board-graph/findings.json`: the findings of the latest build of each board, with that build's id. Replaced on every run.
   - `board-graph/design_checks.csv`: the same as a table.
   It never writes `builds.json`, `waivers.csv`, `signoffs.csv`, `proposals.csv`, `net_annotations.csv` or `revision_attestations.csv`.

4. **Triage.** For every error and warning, look at the schematic PDF (the bundle's `schematic pdf`, rendered with `../panel-review/scripts/render.py`) and confirm it before you report it. A finding that is a reader artefact is dropped from the report and noted; a rule that is wrong for a board is raised with the user, not hidden. Keep notes in `<bundle>/_panel-review/work/triage.md`.
   - **Confirm errors in a second file.** The drawing shows what was drawn, not how Altium joined it. Before you report an error, or anything as a short or an open, confirm it in a file that could prove it wrong: the layout (`.PcbDoc`, read by the layout checks below), the PCB update logs (`Project Logs for <project>/*PCB ECO*.LOG`: "Added Pin To Net" lines), or the drill files. Name that file in the report. If no such file exists, say the finding is unconfirmed.
   - **Layout checks.** When the bundle holds the board's `.PcbDoc` (job.json board `pcbdoc`, else the one `.PcbDoc` beside `project`), the run compares its pads with the graph. `pcb_layout_net_differs` means the schematic reading and the layout disagree on a net. Any graph finding on those pins carries `layout_conflict: true` and a note in its detail. Treat it as a reader artefact until the layout says otherwise.
   - **DRC reports.** Never call an Altium DRC short-circuit line a short from the report alone. The report names the pour's layer (for example `PWR`), not its net, and says nothing about plating. `drc_short_circuit` judges each pad against the layout. *A real short* means plated copper touches two different nets. *Not a short* means a non-plated hole, or pours of one net. *Not settled* means the pad was not found. To check one by hand: `python3 -I _board-viewer/tools/altium_pcb.py "<PcbDoc>" --drc "<report>"`.

5. **Refresh the viewer** with the board-viewer skill. The viewer shows `findings.json` in place of the build's own findings when the build ids match.

6. **Hand over** in plain language: per board, the must-fix items (errors and warnings, one line each, with designators), the counts of info items, what is waived, and the questions for the designer. Say that datasheet rules are not in this run.

## Findings

Each finding has `rule`, `severity`, `category`, `basis`, `detail`, a subject (`ref`, `net`, `lib_ref`, `mpn` or `bom_line`), `subject_key` (`<rule>:<subject>`), `evidence_hash`, `source` (`cross_check`, `graph` or `build`), `status` (`open` or `waived`) and `waiver_id`. Waivers in `waivers.csv` (not revoked) match by evidence hash, then by subject key; a waived finding stays in the file.

| Category | Rule | Severity | Meaning |
|---|---|---|---|
| Build completeness | `netlist_schdoc_mismatch`, `netlist_part_not_in_schdoc` | error | the sheets and the netlist disagree; the board cannot be fully checked |
| | `schdoc_unsupported_feature`, `schdoc_sheet_entry_unlinked` | warning | sheets the reader cannot follow fully (buses, Repeat() symbols, hidden pins, unlinked sheet entries) |
| Drawings & BOM | `bom_lists_dnp_part` | warning | a part marked DNI/DNP on the schematic is on the BOM |
| | `dnp_comment_hidden` | info | a hidden Comment says DNI/DNP but the printed schematic shows a part: read as fitted, confirm with the designer |
| | `bom_omission` | warning; info for non-electrical No-BOM parts | a fitted part has no BOM line; a part kind of "No BOM" is named in the finding |
| | `bom_part_number_differs`, `bom_quantity_mismatch` | warning | BOM and schematic disagree on a part number or a quantity |
| | `bom_designator_not_in_schematic` | warning; info for the bare board | the BOM lists a designator that is not drawn |
| | `bom_description_conflict` | warning | one BOM description gives two voltage ratings or two dielectrics |
| | `preflight_ref_unannotated` | info | `?`/`TBD` designators |
| | `net_annotation_stale` | warning | a PCB-coil annotation matches no net |
| Connectivity | `single_pin_net` | warning; info on an unused IC or connector pin | a net with one pin |
| | `single_live_pin_net` | info | the other parts on the net are DNI |
| | `component_pins_single_net` | warning | every pin of a part on one net (fuse clips, holders, shields and ground-only connectors are skipped) |
| | `component_across_pcb_inductor` | info | the same, across an engineer-confirmed PCB coil |
| | `unconnected_symbol_pins` | info | IC/active pins connected to nothing |
| | `inconsistent_pin_type_across_instances` | warning | one symbol pin typed differently on different parts |
| Signals | `open_drain_no_pullup` | warning | an open-drain or I2C line with no pull-up on its traced path |
| | `open_drain_pullup_offboard` | info | the same, but it leaves through a connector |
| | `control_pin_only_external` | info | a reset/enable input driven only through a connector |
| | `diff_pair_polarity` | warning | a positive pin on the negative leg of a USB/CAN/`_P`/`_N` pair, or the reverse |
| Power & protection | `cap_rating_below_rail` | error above rating; warning tantalum > 50 %, electrolytic > 80 %; info ceramic > 80 % | capacitor voltage from its BOM description vs the rails across it |
| | `protection_not_referenced` | error | a TVS/ESD part with no path to ground or a rail |
| | `power_pin_on_unclassified_net` | info | power pins on a net whose name is not a rail name |
| | `diode_polarity_unknown` | info | two-pin diodes/LEDs with no anode/cathode pin names |
| Build completeness | `schdoc_label_named_like_power_port` | warning | a net label named like a power port (e.g. "GND") with no such port on its sheet, read as a separate net |
| | `pcb_layout_net_differs` | warning | the `.PcbDoc` pads put pins on one net that the schematic reading splits, or the reverse |
| Layout | `drc_short_circuit` | error for a real short; warning when not settled; info when not a short | a DRC report's short-circuit lines, judged against the layout's nets and hole plating |

Traces pass through 2-pin resistors, inductors and ferrites whose far side is not a rail or ground; DNI parts are never traversed.

## Rules

- Never change a bundle's `builds.json`, waivers, sign-offs or other records. Write a waiver only when the user asks, with their reason.
- Do not report a finding you have not looked at on the schematic.
- Do not report an error you have not confirmed in a second file (layout, PCB update logs, drill files), and say which.
- Keep the plugin org-neutral: no customer or board names in anything under `skills/`.
