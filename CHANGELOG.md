# Changelog

## 0.19.0 — 2026-12-10
Checks come from the schematics only. Removes the layout reading added in 0.18.0, and keeps its schematic fix.
- Removed `altium_pcb.py` (the .PcbDoc and DRC report reader). pcb_checks.py no longer adds `pcb_layout_net_differs`, `drc_short_circuit` or `layout_conflict`, and job.json `pcbdoc` and `drc` are no longer read.
- Removed the pcb-checks step that asked for errors to be confirmed in a second file (layout, PCB update logs, drill files). The skill now says not to raise findings from layout outputs such as a DRC report.
- Kept: a net label joins the same-named power port on its own sheet in every scope, and `schdoc_label_named_like_power_port` (warning) when its sheet has no such port.
- Validated: 37 tests pass (2 skipped), including the net-label tests (now tests/test_net_labels.py) and the 0.18.1 hidden-DNI tests. The local regression on 37 real PCB bundles gives the same results as 0.18.1 (the three boards 0.18.1 changes still differ from their stored builds, as they did there).

## 0.18.1 — 2026-12-10
A hidden "DNI" Comment no longer marks a part do-not-install. Found by re-running the review on a 35-board set: some parts carry a Comment of DNI that is hidden on the schematic, while the print shows a part number and the BOM buys the part, and they were reported as `bom_lists_dnp_part`.
- altium.py, pcb_graph.py: parameters hidden on the schematic (`ISHIDDEN=T`) are recorded. A DNI/DNP match in a hidden Comment no longer sets `dnp` and no longer leaves the part off a BOM made from the sheets. A new note, `dnp_comment_hidden` (info), asks to confirm with the designer. A shown DNI Comment works as before.
- Validated: 43 tests pass (2 skipped); the new tests/test_hidden_dni.py fails on 0.18.0. On the 35 boards, findings changed on three only: four `bom_lists_dnp_part` warnings became `dnp_comment_hidden` notes, two notes that followed from reading those parts as DNI are gone, and six test points with a hidden DNI Comment get the new note. The local regression on 37 real bundles is unchanged except for those same three boards.

## 0.18.0 — 2026-12-10
Confirm schematic findings against the layout before reporting them. A review flagged an ESD part as ungrounded, and read an Altium DRC short-circuit report as a power-to-ground short. Neither was true: the layout grounds the part, and the DRC pads sit on non-plated holes.
- altium.py: a net label now joins the same-named power port on its own sheet in every net scope, as Altium does. Before, this only happened in global scope, so a `GND` label beside `GND` power ports became a separate net. A label named like a power port with no such port on its sheet stays separate and is reported (`schdoc_label_named_like_power_port`, warning).
- New `altium_pcb.py`: reads a `.PcbDoc` (pads with net, position, hole and plating; pours with layer, net and outline) and an Altium DRC report (.drc or .html). Each short-circuit violation is judged by the nets the copper really touches and whether the hole is plated. The report names layers, not nets.
- pcb_checks.py: when the board's `.PcbDoc` is found (job.json `pcbdoc`, else the one beside `project`), it adds `pcb_layout_net_differs` (warning) where the layout and the schematic reading disagree on a net, and marks graph findings on those pins `layout_conflict` with a note. It adds `drc_short_circuit` from the DRC report (job.json `drc`, else found near the project): error for a real short, info when it is not one, warning when not settled.
- pcb-checks skill: confirm every error in a second file (layout, PCB update logs or drill files) and name it in the report; never call a DRC short-circuit line a short from the report alone. job-config.md documents `pcbdoc`, `drc` and the label rule.
- Validated: 40 tests pass (2 skipped); new tests/test_layout_checks.py. The local regression on 37 real PCB bundles gives the same findings and rebuilds. On a real board with its layout, the old reading differed from the layout on one net only (the label case fixed here); with this release all 890 pins the two share agree. Both of that board's DRC short-circuit pads were judged non-plated, so not a short.

## 0.17.1 — 2026-12-10
Docs only. CONTRIBUTING.md section 3: a team ledger's location and setup go in your gitignored `CLAUDE.local.md`, and ledger numbers stay out of the repo, its commits and its pull requests. No change to what the plugin does; tests unchanged (31 pass, 2 skipped).

## 0.17.0 — 2026-12-10
One shared board-graph library, and a starter for colleagues who want their own plugin.
- New `skills/panel-review/scripts/boardgraph/bgcore.py`: reading builds.json, picking the latest build per board (optionally per domain), finding bundles, reading waivers and findings.json, making a finding (subject_key, evidence_hash), applying waivers, and the core conformance check that was in the tests. pcb_checks.py, pcb_graph.py, make_viewer.py, shared_analyses.py and panel_to_board_graph.py now use it instead of their own copies. Findings and their hashes are unchanged.
- pcb_graph.py writes `schema_version` `board-graph/1` with `graph.domain` `pcb`. Readers already took a missing domain as pcb, so old `board-graph/0` builds still read the same; users see the new version string on their next PCB build.
- New `tools/new_plugin.py` and `templates/plugin-starter/`: makes a new plugin folder with a working example rule, a copy of bgcore.py (and the viewer with `--with-viewer`), the sample board, tests and a CI workflow. CONTRIBUTING.md section 10 describes it.
- CONTRIBUTING.md: once the tests check passes, contributors may approve and merge their own pull requests. Layout and rule-writing sections point to bgcore.py. The format spec and CLAUDE.md updated to match.
- tools/package.py takes the plugin name from plugin.json.
- Validated: 31 tests pass (2 skipped), new test_bgcore.py and test_starter.py included; the local regression on 37 real PCB bundles gives the same findings, and every rebuilt graph passes the core check with domain pcb.

## 0.16.1 — 2026-12-10
Datasheet links that work from any copy of the viewer. (Was meant for PR 23, but that PR was merged before this change.)
- Library links: `board_viewer.py --datasheet-url <template>` (or job.json `datasheet_url`) links each document to the document library, with `{doc}` replaced by its document number (or `{doc_id}` by the optional `doc_id` column of datasheets.csv), so the link works from any copy of the viewer, including a published one. The local PDF stays as a second "(local copy)" link.
- datasheets.csv may carry a `doc_id` column (the library's document id), used by `{doc_id}`.
- Validated: 20 tests pass (2 skipped); the new cases cover `{doc}`, `{doc_id}` and no link when a row has no doc_id. On a real PCB bundle all 67 parts with datasheets link to their 29 library documents, which open as PDFs for a signed-in user.

## 0.16.0 — 2026-12-10
Datasheet links in the board graph viewer.
- make_viewer.py: when a bundle has a datasheet index (job.json `datasheet_index`, default `datasheets.csv`), each component whose part number is listed gets its documents (`datasheets`: PDF Swallow document number, file, status, and a link relative to the viewer when the file is in the bundle's `specs/`). Part numbers match ignoring case, spaces and hyphens, and through job.json `pn_aliases`. Added only to the viewer's embedded copy; builds.json is still only read.
- board_viewer_template.html: the Components tab gets a Datasheet column when any part has one, and a part's details show its datasheets with a link to the PDF.
- board-viewer skill and references/job-config.md describe it. New test: tests/test_board_graph.py `test_viewer_links_datasheets`.
- Validated: 20 tests pass (2 skipped, as before); on a real PCB bundle with 32 datasheet rows, 67 parts got a datasheet and the links opened the PDFs from specs/.

## 0.15.2 — 2026-12-10
Tests anyone can run, on made-up sample jobs, and a check on every pull request. No change to what the plugin does.
- tests/sample/make_sample.py writes two invented jobs: a PCB board graph with a fault planted for most PCB rules and two waivers (one revoked), and a control panel as the panel review leaves it.
- tests (standard library unittest): pcb_checks.py gives the expected findings, applies waivers and leaves builds.json and waivers.csv alone; both samples follow the board graph core (`core_problems()` checks any build against docs/board-graph-format.md); the panel conversion gives the expected build; the viewer and the shared analyses run; every script compiles.
- test_local_bundles.py (optional, skipped unless PANEL_REVIEW_BUNDLES is set): on a folder of real PCB bundles, copied to a temp folder first, findings and rebuilt graphs must match what the bundles hold.
- .github/workflows/tests.yml runs the tests on Python 3.9 and 3.13 (Linux) and 3.13 (Windows) for every pull request.
- .gitattributes keeps the sample files byte-for-byte (LF) on Windows checkouts, since build ids hash them.
- Validated: 19 tests pass, also on GitHub (3.9 Linux, 3.13 Linux and Windows); the local regression passes on 37 PCB bundles (findings and rebuilds identical).
- CONTRIBUTING.md, CLAUDE.md and .gitignore point to the tests.

## 0.15.1 — 2026-12-09
Docs for contributors: how to change the plugin, and the board graph format other plugins can build on. No change to what the plugin does.
- CONTRIBUTING.md rewritten as a contributor guide: what each skill runs and writes, how to run a panel job and a PCB bundle, how to add a skill, a panel rule or a PCB rule, the rules that always apply (public repo, user records read-only, Python 3.9), checking a change, releasing, and building your own plugin on the board graph.
- CLAUDE.md is now committed: shared rules for Claude Code sessions in this repo. Personal and company-internal notes move to CLAUDE.local.md, which is gitignored.
- docs/board-graph-format.md (new): the builds.json format: build envelope, the core every reader may rely on (components, pins, nets, erc), the panel extension block (graph.ext.panel), schema versions board-graph/0 and /1, the finding shape and findings.json, and the user records (waivers, sign-offs, net annotations).
- README: points to the guide and the format; drops a stale version number. panel_to_board_graph.py: docstring no longer names example panels.

## 0.15.0 — 2026-12-09
Altium multichannel sheets.
- altium.py, pcb_graph.py: a sheet placed by two or more sheet symbols is read once per symbol (a channel), in the natural order of the symbols' names, with the project's ChannelDesignatorFormatString (default `$Component$ChannelAlpha`: C1 -> C1A, C1B ...); each channel's labels, ports and sheet entries stay in that channel. Repeat() symbols and a repeated sheet that itself places sheets are still reported as unsupported.
- intake.py: the designator-clash check and the netlist/BOM matching count multichannel parts per channel, so such a board is proposed as `ok` with its netlist and BOM instead of `conflict`.
- pcb_checks.py: a fitted part's "no BOM line" detail no longer reads as a No-BOM part kind.
- Docs no longer list multichannel sheets as unsupported.
- Validated on three boards that use multichannel sheets: two now build `complete` with 0 netlist errors (one of them was `incomplete` with half its parts); the third (seven channels across two sheets) builds, and its only netlist difference is one capacitor that is in the netlist but on no sheet. The other 34 PCB bundles rebuild with identical parts, nets, pins and cross-checks, and intake proposes the same boards. Findings now cover 37 PCB bundles (288 findings, 78 waived).

## 0.14.0 — 2026-12-09
PCB design findings, phase 1: rules computed from the board graph alone (no datasheets yet).
- pcb_checks.py (new) and the pcb-checks skill: for the latest build of each board in a bundle's `board-graph/builds.json`, writes `board-graph/findings.json` (the build id, ruleset `pcb_checks/1`, and findings in the `erc.findings` shape plus category, basis, source and status) and `board-graph/design_checks.csv`; `--rollup` writes one CSV across a folder of bundles. builds.json, waivers, sign-offs and the other board-graph records are only read.
- The build's SchDoc/netlist/BOM cross-checks become findings, keeping their subject keys and evidence hashes. A fitted part with no BOM line is now a warning (info for a non-electrical part whose kind is No BOM); the bare board listed on the BOM but not drawn is info; a part-number difference that is only an Excel `'` text mark read by an older build is dropped.
- Graph rules: single-pin nets (info on unused IC and connector pins), nets left with one fitted part by DNI parts, parts with every pin on one net (fuse clips, holders, shields and ground-only connectors skipped; info across an annotated PCB coil), unconnected IC pins, symbol pins typed differently on different parts, open-drain/I2C lines with no pull-up (info when the line leaves through a connector), reset/enable inputs driven only through a connector, swapped legs of USB/CAN/`_P`/`_N` pairs, capacitor voltage rating from the BOM description against the rails across it (tantalum 50 %, electrolytic 80 %, ceramic 80 % as info), TVS/ESD parts with no path to ground or a rail, BOM descriptions with two voltages or two dielectrics, power pins on nets not named as rails, two-pin diodes with no anode/cathode pin names.
- Subject keys follow the earlier PCB pipeline's, so its waivers apply: by evidence hash, then by subject key. Waived findings stay in the file, marked. A build written before this ruleset keeps its findings for rules not computed here (the datasheet rules), marked `source: build`.
- make_viewer.py: the viewer shows `findings.json` in place of a build's own findings when it is for the same build; the Findings tab names a BOM line as the subject when there is no part or net.
- Validated on 35 built PCB bundles (274 findings, 78 of them waived): the three bundles with earlier-pipeline findings and waivers get every earlier finding of a computed rule again (or a renamed cross-check), every waiver still matches, and the datasheet findings are carried; the known DNI-on-BOM and missing-BOM-line cases come out as warnings. No builds.json, waivers or sign-offs changed (hashes compared before and after).

## 0.13.2 — 2026-12-08
Fixes from bundling a 35-board Altium archive (two-part op-amps, board names typed with spaces).
- altium.py `read_board`: a pin with no `OWNERPARTID` field belongs to Part Zero, the pins shared by every part of a multi-part component (Altium leaves the field out when it is 0). Those pins were skipped, so the power pins of a dual op-amp drawn as parts A and B were missing from the sheets and every rail they sit on failed the netlist cross-check. On the test board (two LMP2232 dual op-amps): 4 cross-check errors and `incomplete` before, 0 errors and `complete` after.
- intake.py `--write-job` / `--split`: refusing a group name now says which characters are allowed and suggests a usable name (spaces and brackets become `_`).
- Regression: 35 PCB bundles (the two reference bundles, the earlier pilots and 31 new boards) build with identical nets and pins to 0.13.1; only the test board's cross-checks change.

## 0.13.1 — 2026-12-08
Fixes from the first PCB run on a board outside the reference pair (a 7-sheet hierarchical controller board, ACCEL netlist, xlsx BOM).
- altium.py `read_netlist`: an ACCEL net name ends at the next quote. A backslash is Altium's overbar mark (`F\T\D\I\_\R\E\S\E\T\`), not an escape; it was read as one, so the name ran on into the next node and that node (a test point) was lost.
- pcb_graph.py: when the netlist disagrees with the sheets under Altium's Automatic net scope and job.json has no `net_scope`, the other scopes are tried and the best match is kept, with a note in the output and in `sources.versions.net_scope_note`. A board's `net_scope` in job.json is now honoured by pcb_graph.py (it was read only by the panel-side reader). On the test board the project uses global names although it has sheet entries: 27 cross-check errors before, 0 after.
- altium.py: in global scope a net label joins the same-named power port.
- altium.py `netlist_mismatch`: a netlist pad `<pin>_<n>` (a footprint with two pads for one drawn pin, such as a USB shell) is compared as its drawn pin.
- Designators `CR` are diodes and `B`/`BT` batteries (they were `other`). A leading `'` (Excel text mark) is dropped from a sheet's Manufacturer Part Number in the parts list.
- Net classes: `12VDC` is power 12 V; nets with UART/USART/I2C/SPI/USB tokens are buses; `VBATT` is a rail; a rail-named control signal (`VBUS_EN_SINK`, `12V_PG`) is no longer called power.
- Reference bundles: both build identically to 0.13.0 (parts, nets, pins, net classes, element types, cross-checks).

## 0.13.0 — 2026-12-08
Splitting a mixed folder copies each panel's supporting documents with it.
- intake.py survey: each panel group gets a `supporting` list, shown as `+ supporting:` lines: the folder's other documents (field wiring, P&ID, equipment BOM, IO lists, datasheets.csv …) that go with that panel. Files go to the nearest panels in the folder tree; a name with a word only some panels have (north/south) goes to those panels only, anything else to every nearest panel (shared). Files near a board's files, named with a board's number, Altium files, `job.json`, a PCB bundle's members list (`members.csv`, found by its `filename,role` header even when renamed), unplaced E3 schematics, and files above both boards and panels are left out.
- intake.py `--split`: copies each panel's `supporting` files too. A panel's drawings and supporting files keep their layout below the folder they share (`files/…`, `where-used/…`, `field wiring/…`). The split folder's intake.json keeps the list. Originals are only read; refuses if two files would land on one name.
- intake.py `--write-job`: a panel's `field_wiring` is filled when exactly one supporting PDF is named field wiring (or field device wiring). `pid` and `equipment_bom` need sheet settings and are still filled in step 5.
- panel-setup skill: show the supporting list when confirming; no more copying by hand. job-config.md documents the rules.
- Validated on mixed test folders (flat and in sub-folders) with two PCB bundles and two panels with shared and per-panel documents: each panel got its own field wiring plus the shared P&ID, equipment BOM and IO list; no board file went to a panel.

## 0.12.0 — 2026-12-08
panel-setup splits a folder that holds several boards, or boards and panels, mixed together.
- intake.py `--split <folder> [--dest <parent>]` (new): copies each confirmed group's files into its own bundle folder, `<dest>/<name>/` (board files under `files/`; default `<folder>/_bundles/`), and writes that folder's intake.json and job.json. The original files are only read. Refuses, copying nothing, when a target folder exists, a group is still conflict, or two members share a file name.
- intake.py survey: the summary ends with a `mixed folder:` line when there is more than one board, or boards beside panels (several panels alone are a normal panel job). `_bundles/` is skipped.
- intake.py `--write-job`: warns when a new entry reads the same schematic or sheets as an entry already in job.json under another name, so a drawing is not reviewed twice.
- board_viewer.py: a folder split into `_bundles/` is not listed as a PCB bundle to build; the bundles inside it are found as usual.
- panel-setup skill: step 5 covers mixed folders (ask, then `--split`) and the duplicate warning. pcb-graph skill and job-config.md updated.
- Validated on a folder mixing two reference PCB bundles: the split gives one bundle each, with the same graphs as their own folders.

## 0.11.0 — 2026-12-08
panel-setup sets up PCB bundles too, and the PCB board graph is built from the job.json it writes.
- intake.py: skips the plugin's own folders (`board-graph/`, `_board-viewer/`, and a `specs/` holding panel-parts' `manifest.csv`, as well as `_panel-review/`), so a re-run on a bundle that already has outputs proposes the same board. A board's schematic PDF print joins its group as `schematic pdf` when exactly one PDF beside the sheets carries the board number (or its first two hyphen segments) and is not named as a markup.
- intake.py `--write-job`: board entries also carry `schematic_pdf` and `project`. When every confirmed group is a board (a PCB bundle) and there is no job.json yet, it writes a short boards-only job.json (`cad: "altium"`, no panel settings).
- pcb_graph.py reads the board from `<bundle>/job.json` (`schdoc` as a list or folder/glob, `netlist`, `bom`, `schematic_pdf`, `project`); `--board <name>` picks one when there are several. Without a job.json it still finds the files by extension. The new build follows the latest build of the same board, matched by name, or the only board in builds.json when job.json has one board. A new builds.json names the board as job.json does.
- `pcb_graph.py --job-json` is removed (it stops with a pointer to panel-setup); panel-setup writes the job.json the datasheet steps use.
- panel-setup skill: covers PCB bundles; the hand-over points boards to panel-parts sections A and B, then the pcb-graph skill. pcb-graph skill: set up with panel-setup first; job-config.md documents the new board keys.
- Validated on two reference bundles: intake proposes one board each with sheets, netlist, BOM (and project) and the schematic PDF, leaving a markup PDF out; builds from job.json have identical parts and nets to builds found by extension. Panel proposals are unchanged (panel pairing code not edited).

## 0.10.0 — 2026-12-08
PCB board graphs from the .SchDoc sheets alone.
- pcb_graph.py: the netlist and the BOM are optional. Without a netlist, nets come from the .SchDoc sheets (named as Altium's netlist names them: power port, net label, port, sheet entry; two different names in one tier fall back to `Net<REF>_<pin>`; a pin with only a wire stub is a single-pin net, a bare pin is not). Without a BOM, part numbers, manufacturer and BOM lines come from the sheets' parameters (`altium.board_bom`). When either file is present it is cross-checked as before. Checks that could not run are listed in `graph.cross_checks.skipped`, and `conventions.sources` says where the nets and part numbers came from.
- altium.py: `read_board` groups carry `wired` (a wire, label, port or sheet entry touches the group). Nothing else changes; panel and board graphs are as before.
- Validated on two reference bundles with the netlist and BOM removed: parts, part numbers, net names, net membership, pin names, ERC pin types and net classes match their netlist builds. One bundle gains 4 single-pin nets (wire stubs on unused IC pins) that its ACCEL netlist export leaves out; the other bundle's Protel netlist includes its 72 single-pin nets and matches exactly.
- pcb-graph skill: only the .SchDoc sheets are required. board_viewer.py `--list` names a folder with .SchDoc sheets and no board graph as a PCB bundle to build (it no longer needs a .NET).

## 0.9.1 — 2026-12-08
A part is covered when PDF Swallow has a document filed under its exact part number, even if check_bom matched something else.
- ds_coverage.py: when check_bom finds a part only by content or file name (a family or a sibling document), the saved list_documents replies for that part are read too. A document whose own primary part number equals the BOM part number (often hand-assigned, which check_bom does not see) makes the part `covered`, listed first with `match_method` `list_documents`. Before, such parts stayed `check`.
- Effect on two reference PCB bundles: 2 parts move from check to covered (an RGB LED and an ADC whose documents carry the exact code as a hand-assigned primary); the other check rows are family or variant documents and stay check.

## 0.9.0 — 2026-12-08
The plugin builds PCB board graphs (graph only; design findings are a later, separate step).
- pcb_graph.py (new) and the pcb-graph skill: builds `board-graph/builds.json` (board-graph/0, the shape the board viewer and shared_analyses.py already read) for a PCB bundle from its Altium `.SchDoc` sheets, its `.NET` netlist and its BOM; the schematic PDF is recorded in provenance. Nets and members come from the netlist; pin names, ERC pin types, parameters and footprints from the SchDoc; part numbers, manufacturer and BOM line from the BOM by designator. Nets are classed ground/power (with nominal voltage)/bus from their names, and engineer-confirmed PCB coils from `net_annotations.csv` are applied.
- Cross-checks, recorded in `graph.cross_checks` (not as findings): SchDoc connectivity against the netlist net by net, netlist parts missing from the sheets, BOM designators not drawn, BOM vs schematic part numbers, BOM quantity vs designator count, DNI parts on the BOM, fitted parts with no BOM line. A netlist/SchDoc disagreement marks the build incomplete.
- `erc.findings` is left empty.
- Never overwrites an existing `builds.json`: the new build goes to `board-graph/plugin_build.json` with `plugin_build_compare.md` (connectivity, pins, parts, net classes, cross-checks). `--append` adds it to `builds.json` after the last build. A bundle with no `builds.json` gets one with build 1. Waivers, sign-offs, proposals and attestations are not read or written.
- Datasheets for PCB bundles use the panel-parts mechanism unchanged: `pcb_graph.py <bundle> --job-json` writes a boards-only `job.json` (never replacing one), then panel-parts section A (`bom_parts.py`, `check_bom`/`list_documents`, `ds_coverage.py --stems`, download, `ds_verify.py`, hand-over for upload) and section B run with `--job <bundle>`. The pcb-graph skill walks through it.
- board_viewer.py `--list` names PCB bundles (SchDoc + netlist) that have no board graph yet.
- Validated on two existing bundles: parts, nets, net membership, pin names, ERC pin types and net classes identical to their latest builds; SchDoc and netlist agree on every net.
- Panel review scripts unchanged (altium.py, bom.py and the check scripts were not edited).

## 0.8.0 — 2026-12-08
Every panel review writes its board graph and refreshes the board graph viewer.
- board_graph.py (new, last step of `run_all.py outputs`): writes `<job>/board-graph/builds.json` from the panel review outputs with `boardgraph/panel_to_board_graph.py` on every run, then rebuilds `board_graph_viewer.html`. When the job's parent folder holds other bundles (folders with `board-graph/builds.json`), the viewer goes in the parent folder with every bundle found there; otherwise in the job folder with this job only. A job whose `builds.json` holds a non-panel build is not written (one line, the stage carries on). Other bundles are only read. Written in place, no temp files. Standard library only.
- boardgraph/board_viewer.py: a bundle whose `builds.json` will not load is skipped and named (`skip bundle …`) instead of stopping the viewer build.
- panel-report step 1 lists the two new outputs; after a cloud run, run `board-viewer` on the parent folder. The hand-over says where the refreshed viewer is. board-viewer, panel-review and README note that the report stage now does this.
- Design-check findings unchanged: no check script was touched.

## 0.7.1 — 2026-12-08
No pin on two nets: unlabelled contact terminals, captions and repeated labels.
- build.py: synthetic names for unlabelled symbol pins are numbered per device and function across the whole drawing (p1, p2, p3 …). They were numbered per detected box, and a contact's two terminals are two boxes, so both ends of every field contact (FAULT, ALARM, level switches, run contacts) were called `p1` and that pin sat on the 24 V common and on the input wire at once.
- extract.py: a caption that is not a device tag (`ATS FAULT`) drawn closer to a symbol than the nearest tag now names the symbol, instead of the symbol borrowing the tag of the contact below it. Such devices are `field_device`.
- extract.py: `LS 101 (SYSTEM D)` is read as LS-101 with function `SYSTEM D`, so a tag reused in a second system no longer merges with the first.
- boardgraph/panel_to_board_graph.py: one label drawn on several terminals of a part (a supply's three `-` outputs) becomes `-#1`, `-#2` in the board graph, with `pin_name` keeping the drawn label; `FAULT/p2` counts as using device pin `p2` for `unconnected_pins`; CSVs are read with `utf-8-sig`, so a freshly exported `load_budget.csv` (with a BOM) no longer fails the conversion.
- Effect on the reference job: pins on more than one net 23/28 → 0/0; nets unchanged except the re-attributed caption contacts; design-check findings unchanged apart from member lists in one signal-name collision message.

## 0.7.0 — 2026-12-08
The board graph viewer ships with the plugin.
- board-viewer skill (new): "open the board graph viewer" finds every bundle with `board-graph/builds.json` in a folder (up to three levels down), refreshes a panel job's `board-graph/builds.json` when the panel review outputs are newer, and writes one self-contained `board_graph_viewer.html` with the latest build of each board and panel (Home, Summary, Components, Nets, Neighbourhood, Findings, Where-used, Wires). Can publish it as a private artifact.
- scripts/boardgraph/ (new): `board_viewer.py` (the entry point), `board_viewer_template.html`, `make_viewer.py`, `panel_to_board_graph.py` (panel review -> board-graph/1 builds, core + `ext.panel`), `shared_analyses.py` (the five analyses on the shared core). Standard library only.
- Never writes a `builds.json` that holds a PCB build, never writes inside `_panel-review/`. A bundle whose `builds.json` will not load is skipped and named.
- panel-report hand-over offers the viewer; panel-review lists it.

## 0.6.1 — 2026-12-07
A part is not missing until the library has been searched by its family name.
- ds_coverage.py `--stems`: for every part still `missing`, prints search stems, longest first, cut generically at hyphens, at the end of the leading run of letters, digits and hyphens (underscore, `#`, `.`, `(` and the like start packing, reel or value suffixes), and after each digit run inside the first segment. No stem is shorter than 4 characters, only digits, or ends in an all-digit segment. No vendor tables.
- ds_coverage.py: the manual-assignment mark (` ✓`) after a primary part number in `list_documents` replies is ignored when comparing. A family hit stays `check`; only a primary equal to the BOM part number is `covered`.
- panel-parts section A, step 1: after `check_bom`, run `ds_coverage.py --stems`, search `list_documents` by `part_number` and `filename` for each stem until something is found, save every reply under the BOM part number, then re-run `ds_coverage.py`. Only parts still missing go to download.
- references/datasheets.md: datasheets are often filed under the family name.

## 0.6.0 — 2026-12-07
Datasheet coverage and verification.
- ds_coverage.py (new): reads every panel and board BOM, plus the `check_bom` reply and optional `list_documents` replies that Claude saves in the work folder, and writes `datasheet_status.csv`. Each part number gets `need` (required or optional) and `library` (covered, check, missing or unchecked), with the matched documents and the library's primary part number. A match counts as covered only when the document's own primary part number equals the BOM part number, ignoring case, spaces and hyphens. Content, filename and variant matches are `check`.
- Board parts: actives are required. Resistors, capacitors, ferrite beads, test points, fiducials, mounting holes and the bare board are optional. The designator prefixes can be overridden with job.json `datasheet_need`.
- ds_verify.py (new): checks a downloaded PDF against a part number and gives one of `exact`, `decoded`, `family-only`, `wrong` or `unreadable`. It quotes page evidence, and reports whether the manufacturer is named, the document revision or date, and any preliminary, draft, obsolete or not-recommended marking. `decoded` needs the family stem on page 1–2 or an ordering page, and an ordering page of that family that accounts for every remaining piece of the code. The segmentation rule is generic, with no vendor tables. A code met only in a related-parts table, an application note or a table of contents is `wrong`. `--manifest specs/manifest.csv` writes `verdict` and `evidence` into the manifest.
- panel-parts section A: coverage first (check_bom and list_documents saved, then ds_coverage.py); `check` rows confirmed in PDF Swallow by the same verdicts; required missing parts found on the manufacturer's site, downloaded and verified; hand-over table and upload request. Section B's re-check uses the same rules.
- Docs: verdict rules and board need in references/datasheets.md, `datasheet_need` and datasheet_status.csv in job-config.md, README.

## 0.5.0 — 2026-12-03
Folder intake: point setup at a folder, confirm what it found.
- intake.py (new): `--folder <job>` walks the job folder (skipping `_panel-review/`) and writes `_panel-review/work/intake.json`. Every file gets a kind (Altium sheet, project, netlist and the Altium files nothing reads yet; BOM; E3 parts list; possible E3 schematic, a low-confidence heuristic with what it saw; other PDF; non-BOM spreadsheet or CSV; Visio; AutoCAD; image; other) and the reader that will handle it, or `none yet` and why. Nothing else in the folder changes.
- Board grouping, strongest signal first: the `.PrjPcb` document list, the sheet hierarchy, the `.NET` by its ProjectName header or designator overlap, then the BOM by designator overlap with its P/N and Revision header as evidence. Every group lists its evidence. A board whose sheets repeat a designator is marked `conflict` with the designators; sheets that fit no group, are reachable from two top sheets, appear in two netlists, or are named by a sheet symbol but missing are listed as unplaced with the reason.
- Panel grouping: a possible E3 schematic PDF and a BOM pair by shared drawing number or file-name stem; an ambiguous match stays unpaired.
- `--write-job <job>` writes `boards` and `panels` entries to job.json for the groups marked `"confirmed": true` only. It refuses when nothing is confirmed, when a confirmed board still repeats a designator, or when an entry of the same name exists (unless `--replace`).
- panel-setup steps 2–5: run intake, show the proposed groups, evidence, unplaced and unsupported files, confirm in one question, then write job.json; the E3 checks (CAD format, `pages`, `title_rect`) apply to confirmed panels.
- Docs: intake.json in job-config.md, README.
- A boards-only job runs end to end without pymupdf: `graph_build.py`, `validate.py` and `markups.py` print "no panels in job.json, skipped" and exit before importing it. A job with panels and no pymupdf stops at the first stage that needs it with one line naming the package and the install command, not a traceback (new `cfg.skip_without_panels` and `cfg.require`). Panel behaviour with pymupdf installed is unchanged.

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
