---
name: panel-graph
description: Stage 3 of a panel design review. Use when the user says "build the panel graph", "extract the schematic", "/panel-graph", or after the datasheets are in place. Extracts every E3.series schematic sheet into a physical-net wiring graph, proposes the role tags, self-checks the extraction, and compares field-wiring documents with the schematic.
---

# Panel review: wiring graph

Load the `panel-review` skill first if it is not already loaded. Conventions: `references/e3-conventions.md`.

## Steps

1. **Run the graph stage**: `scripts/run_all.py --job <folder> graph` (graph_build, altium for boards, enrich, validate, markups). The markup scan's results are read and resolved in the checks stage; mention the count in the hand-over. See "Running the scripts" in `panel-review`.

2. **Read the self-check** (`_panel-review/work/<panel>_selfcheck.json`) and judge it:
   - `xref_ok` should be n/n. Each failed off-page reference is a missed connection; render that sheet and fix the cause before going on.
   - `issues`: unresolved pins, dangling wires, unpaired off-page arrows. A few are normal (title-block text, symbols without pins); dozens mean a convention differs from E3 defaults.
   - `bom_not_drawn` and `drawn_not_in_bom`: field devices are expected in the second list; panel devices are not.
   - `signal_name_collisions` and `multi_breaker_nets`: expected to be few; each becomes a finding.

3. **Spot-check by eye.** Pick three sheets of different kinds (power distribution, PLC I/O, field terminals). For each, `scripts/render.py <panel> <sheet>` and compare five wires in the image with `<panel>_wires.csv` / the graph (both ends, gauge, colour). Report the result in one line. If any disagree, find the cause before running checks.

4. **Propose role tags.** Run `scripts/roles.py --job <folder>`; it proposes the disconnect and its pins, main breaker, PE bars, 0 V and neutral bars, and per panel the safety relay and bus relay, and lists FLA texts found on the sheets. Check its proposal against the drawing and complete the rest:
   - `nets.disconnect` and its load-side pins, `nets.main_breaker` (first breaker after the disconnect),
   - `nets.pe_bars` (terminals/bars the green-yellow conductors land on), `nets.dc_commons` (0 V distribution blocks), `nets.ac_neutral_bars`,
   - per panel `safety_relay` (safety relay part in the BOM) and `bus_relay` (relay whose coil is driven from a safety-relay output and whose contacts switch AC loads),
   - `colours` (the colour used per net role, by majority),
   - `motor_tag_regex`, `valve_tag_regex`, `ac_fla` (FLA values printed on the drawing next to loads), `panel_fla` and `nameplate` (sheet 1).
   **Ask** the user to confirm in one question, showing your proposal as the recommended option. Write the confirmed values to job.json.

5. **Field wiring.** If job.json has `field_wiring` documents, the validate step compares them with the schematic: status per wire (match, strip renamed, terminal moved, wire reassigned, wire not in this revision). Many "strip renamed" rows usually mean the field-wiring document is from an older revision; report that as one finding, not one per wire.

6. **Boards** (job.json `boards`, Altium `.SchDoc`): `altium.py` writes `<board>_graph.json`, `<board>_bom.json` and `<board>_selfcheck.json`. Read the self-check:
   - `netlist_export_mismatch` and `bom_export_mismatch` should be 0. A non-zero count means the `.NET` or BOM export differs from the schematic, usually because an export is out of date; report it to the user as one finding per board, citing the listed nets or lines in the graph's `checks`.
   - `incomplete: true` means the sheets use something the reader does not handle yet (buses, harnesses, Repeat() sheet symbols, hidden pins), or a sheet entry has no matching port; see `issues`. Tell the user which sheets, and that those nets may be missing connections. If the export cross-check fails on many nets of a flat or single-sheet design, check `source.net_scope` against the project's net identifier scope and set `net_scope` in job.json.
   - `bom_excluded` counts parts left off the BOM (do-not-install, no-BOM component kinds, no part number); the graph's `checks.bom_excluded` lists them with the reason.
   A board graph covers connectivity (nets as `REF:pin`), pin names and the BOM. It has no wires, and no panel checks, viewer or build/test pack run on it.

7. **Hand over** in a few lines: devices, wires, nets per panel, cross-reference result, spot-check result, field-wiring status, and the role tags confirmed; per board, nets, BOM lines and the two cross-check results.

## If the extraction is wrong

- Fix the cause in the extractor rather than patching the graph by hand; re-run the stage.
- Common causes: a different wire colour or line width, terminal symbols of another size, off-page labels in another format, title block in another position. See `references/e3-conventions.md`.
- If a drawing convention cannot be handled, record the affected sheets as "not graph-checked" and check them by eye in the checks stage.
