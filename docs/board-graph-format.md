# Board graph format (builds.json)

The board graph is how this plugin hands a design's connectivity to anything else: the board viewer, the PCB checks, and plugins written by other people. This page is the contract. It describes what the writers in this repo produce today; where the writers differ, it says so.

Status: describes `board-graph/1` as written by plugin version 0.17 (PCB and panel builds), and the older `board-graph/0` PCB builds still found in job folders. Readers in this repo use only the **core** (section 3) and so work on both. `skills/panel-review/scripts/boardgraph/bgcore.py` implements the reading, finding and waiver rules on this page; use it rather than writing your own.

## 1. Where it lives

Each job or PCB bundle folder has a `board-graph/` folder:

```
<job or bundle>/board-graph/
  builds.json            every build of every board in this folder (this page)
  findings.json          design findings for the latest build of each board (pcb_checks.py; section 6)
  design_checks.csv      the same findings as a table
  waivers.csv            findings an engineer accepted (user record; section 7)
  signoffs.csv           builds an engineer signed off (user record)
  net_annotations.csv    engineer notes on nets, e.g. a PCB-trace coil (user record)
  ...                    other records written by other tools; leave them alone
```

A folder holds **PCB builds or panel builds, never both.** A folder of mixed boards and panels is split into one folder each at setup.

## 2. builds.json

A JSON array. Each element is one **build**: one board, read from one set of source files at one time.

- Builds are **appended, never edited or removed.** A new build of a board gets `build_no` one higher than that board's last build. Earlier builds stay as the history.
- A file can hold builds of several boards (a panel job with two panels has one build per panel). Group by `graph.board`.
- **Readers use the latest build of each board:** the highest `build_no` for each `graph.board`.
- Encoding UTF-8. Absent values are `null`, never `""`.

### Build envelope

| Field | Type | Meaning |
|---|---|---|
| `build_id` | string (UUID) | Stable id of this build. Findings and sign-offs point at it. Deterministic: the same inputs give the same id. |
| `build_no` | int | 1, 2, 3 ... per board. |
| `schema_version` | string | `board-graph/0` or `board-graph/1` (section 5). |
| `mode` | string | `hookup` (PCB) or `panel`. |
| `incomplete` | bool | True when the writer knows the graph is missing something (e.g. the netlist and the sheets disagree). Same as `graph.completeness == "incomplete"`. |
| `graph` | object | The graph (section 3). |
| `summary` | object | Counts for list views: `components`, `nets`, `pin_instances`, `completeness`, `erc` (counts by severity), PCB also `cross_checks`, `net_class_counts`, `bom_lines_matched`. |
| `sources` | object | `board`, `bundle_id` (PCB; stable per board across builds), `members` (source files with `name`, `role`, `sha256`), `versions` (`builder`, and for PCB `schema`, `net_scope`). |
| `created_at` | string | ISO 8601 UTC. |
| `compact` | null | Reserved. |

## 3. The core

Everything under `graph` that every writer produces and every reader may rely on. A reader that uses only these fields works on PCB and panel builds alike (`skills/panel-review/scripts/boardgraph/shared_analyses.py` is an example).

### graph (top level)

| Field | Type | Meaning |
|---|---|---|
| `board` | string | Board or panel name. Unique within the folder. |
| `build` | int | Same as the envelope's `build_no`. |
| `domain` | string or absent | `panel` on panel builds. **Absent on PCB builds: treat a missing domain as `pcb`.** |
| `mode` | string | As in the envelope. |
| `schema_version` | string | As in the envelope. |
| `completeness` | string | `complete` or `incomplete`. |
| `components` | list | Parts (below). |
| `pins` | list | Pin-to-net connections (below). |
| `nets` | list | Nets (below). |
| `erc` | object | Findings stored with the build (below). |
| `summary` | object | Counts: `components`, `nets`, `pin_instances`, `net_class_counts`, `bom_lines_matched`, `components_with_datasheet`, and writer-specific extras. |
| `provenance` | object | `schema: "provenance/1"`, `members` (source files: `name`, `role`, `sha256`, panels also `doc_number`), PCB also `digest`. |
| `conventions` | object | Human-readable notes from the writer on how to read the fields. Informational; do not parse. |
| `ext` | object or absent | Domain extensions (section 4). |

### graph.components[]

| Field | Type | Meaning |
|---|---|---|
| `id` | string | `C::<label>`. Unique in the build. |
| `label` | string | Reference designator (PCB `U3`) or device tag (panel `K-12`). |
| `element_type` | string | Kind of part. PCB: `ic`, `resistor`, `capacitor`, `inductor`, `ferrite`, `diode`, `led`, `transistor`, `crystal`, `relay`, `connector`, `switch`, `battery`, `testpoint`, `other`. Panel: `circuit_breaker`, `disconnect`, `power_supply`, `relay`, `terminal_strip`, `plc_controller`, `plc_io_module`, `pushbutton`, `field_device`, `hmi`, `enclosure`, ... and `unlisted` for a tag that appears on a net but not in the device list. Treat unknown values as `other`. |
| `part_number` | string or null | Manufacturer part number. |
| `manufacturer` | string or null | |
| `description` | string or null | BOM or schematic description. |
| `bom_line` | int or null | BOM line the part came from. |
| `bom_status` | string | `present`, `missing` (no BOM line), `dnp`, `exempt` (test points, fiducials, holes: kinds that never have a BOM line), `absent` (panel: not on the BOM). |
| `dnp`, `dnp_source` | bool, string or null | Do-not-populate, and where that came from. |
| `sheet` | string or null | Schematic sheet the part is on (first one if several). |
| `datasheet` | string or null | PDF Swallow document number. |
| `unconnected_pins` | list of strings | Pins of the part that are on no net. |

PCB builds add `value`, `value_si`, `value_source`, `footprint`, `package`, `lib_ref`, `comment`, `model_status` (`passive`, `mechanical`, `dnp`, `library`, `none`), `rating`, `pass_through`, `bom_notes` and datasheet-match fields. Use them when present; don't require them.

### graph.pins[]

One entry per pin connected to a net: an edge from a component to a net.

| Field | Type | Meaning |
|---|---|---|
| `source` | string | Component `id` (`C::U3`). |
| `target` | string | Net `id` (`N::SDA`). |
| `pin` | string | Pin designator. Panel sub-elements are written `ELEMENT/pin` (a relay coil `K-12[COIL]:A1` becomes component `C::K-12`, pin `COIL/A1`); a label repeated on several terminals of one part gets `#1`, `#2`. |
| `pin_name` | string or null | Pin name from the symbol (`VDD`, `SDA`). |
| `electrical` | string or null | PCB symbol pin type: `Input`, `Output`, `IO`, `OpenCollector`, `Passive`, `HiZ`, `OpenEmitter`, `Power`. Null on panel builds. |
| `electrical_source` | string or null | `schematic`, or `default` when the symbol left it out (Altium then means Input: treat with care). |
| `polarity`, `polarity_source` | string or null | `anode`, `cathode`, `unknown` on diodes and LEDs; null elsewhere. |
| `function`, `function_source` | string or null | Pin function from a datasheet, when known. |

PCB builds add `ds_name`, `ds_type`, `output_role` and `role`; panel builds add `drawn_as` (the pin as drawn).

### graph.nets[]

| Field | Type | Meaning |
|---|---|---|
| `id` | string | `N::<name>`. Unique in the build. |
| `label` | string | Net name. |
| `net_class` | string or null | `power`, `ground`, `bus`, and on panels `ac_line`, `ac_neutral`, `protective_earth`. Null for signals and anything unclassified. |
| `net_class_source` | string or null | The rule that set it (`rule:ground`, `rule:psu_output(PS1:+)`, ...). |
| `voltage` | number or null | Nominal volts, when known. |
| `voltage_source` | string or null | Where the voltage came from (`name`, a rule). |
| `active_low` | bool | True only for an explicit mark in the name (overbar, leading `~ ! /`, trailing `#`). |
| `pcb_inductor` | object, optional | PCB only: an engineer confirmed this net is a PCB-trace coil (from `net_annotations.csv`). Its pins are on the coil, not tied together. |

### graph.erc

Findings stored with the build: `count`, `by_severity` (counts), `findings` (list, finding shape in section 6). PCB builds written by this plugin leave `findings` empty, because PCB findings are a separate step (`findings.json`); builds from older tools may carry their own. Panel builds carry the panel review's findings.

### Writer-specific top-level fields

Not core; may be missing. PCB: `cross_checks` (sheets vs netlist vs BOM disagreements, in the finding shape), `insights` (rails, buses, functional blocks, coverage), `datasheet_coverage`, `unconnected_schematic_components`, `spice`, `spice_validation`. Panel: `datasheet_coverage`.

## 4. Extensions: graph.ext.<domain>

Data that only one kind of design has goes under `graph.ext.<domain>`, never in the core. Readers ignore extensions they don't know. A new domain picks a new key.

### graph.ext.panel

Written on panel builds. Everything the panel review knows that a PCB does not have:

| Field | Type | Meaning |
|---|---|---|
| `source_graph` | object | The panel graph this build was made from: `file`, `schema`, `sha256`. |
| `sheets` | object | Sheet number → sheet title. |
| `devices` | object | Device tag → `pins`, `functions`, `sheets`, `bom` (lines: `pos`, `pn`, `qty`, `supplier`, `description`), `pn`, `pin_aliases`, `datasheets` (`file`, `doc_number`, `in_pdf_swallow`), and equipment/P&ID fields when the job has them. |
| `wires` | list | Each wire: `number`, `gauge`, `color`, `field` (bool: leaves the panel), `ends` (each `kind`, `device`, `func`, `pin`, `sheet`, `zone`), `sheets`, `zones`, `net`. |
| `jumpers` | list | `sheet`, `members` (pins), `net`. |
| `cables` | list | `id`, `pn`, `field`, `sheet`, `zone`, `ends` (`device`, `func`, `port`). |
| `net_signals` | object | Net id → `signals` (signal names drawn), `wires`, `sheets`. |
| `checks` | object | The extractor's self-checks by kind (cross-reference labels, duplicate pin labels, signal-name collisions, ...). |
| `tag_reconciliation` | object | Tags in the schematic vs the P&ID: `in_schematic_and_pid`, `schematic_only`, `pid_only`, `note`. |
| `inferred_devices` | list | Devices inferred from wiring rather than drawn: `sheet`, `device`, `via`. |
| `bom_designations_not_drawn` | list | BOM tags with no device on the drawings. |
| `datasheet_coverage` | list | Per device: `device`, `category`, `part_numbers`, `docs`, `covered`. |
| `issues` | list | Extraction problems. |
| `load_budget` | list | Per breaker and load: `breaker`, `rating_a`, `load_a`, `device`, `amps`, `basis`, `estimate`, `transient`. |
| `fieldwiring_vs_asbuilt` | list | Field-wiring document vs schematic, per wire, with `status`. |
| `panel_config` | object | The panel's entry from job.json (schematic, BOM, revision, role tags ...). |

The board viewer uses `wires` from this block; nothing else in the repo reads it.

## 5. Versions

| `schema_version` | Written by | Difference |
|---|---|---|
| `board-graph/0` | `pcb_graph.py` before plugin 0.17.0 (builder `panel-review pcb_graph/1`), and an earlier PCB pipeline (builder `board-graph-builder/1`); builds may still sit in job folders | PCB only; no `graph.domain`, no `ext`. |
| `board-graph/1` | `pcb_graph.py` from 0.17.0 (`graph.domain` `pcb`), and `boardgraph/panel_to_board_graph.py` (builder `panel-to-board-graph/0.1-pilot`, `graph.domain` `panel`) | Same core, plus `graph.domain` and `graph.ext.<domain>`. |

A reader should accept both, take a missing `graph.domain` as `pcb`, and check `schema_version` only to refuse versions it doesn't know. When the core changes in a way that breaks readers (a field renamed, removed or redefined), the version goes up and the CHANGELOG says what changed. Adding a field doesn't change the version.

## 6. Findings

Findings in `graph.erc.findings`, `graph.cross_checks.items` and `findings.json` share one shape:

| Field | Type | Meaning |
|---|---|---|
| `rule` | string | Rule name, e.g. `open_drain_no_pullup`. |
| `severity` | string | `error`, `warning`, `info` (PCB); panels also use `review`. |
| `detail` | string | Plain-language description: what, where, what to do. |
| `subject_key` | string | `<rule>:<subject>`, e.g. `open_drain_no_pullup:net=SDA`. **What a waiver names**, so it must stay stable across builds for the same problem. |
| `evidence_hash` | string | sha256 of canonical JSON `{rule, subject, inputs}` (PCB) or `{rule, subject, detail}` (panel). Changes when the evidence changes. |
| `ref`, `refs`, `net`, `wire`, `lib_ref`, `mpn`, `bom_line` | optional | What the finding is about. |
| `category`, `basis`, `status`, `source` | optional | Added by pcb_checks.py and the panel review: grouping, what the rule is based on, `open`/`waived`, and where it came from (`graph`, `cross_check`, `build`). |

`findings.json` (from `pcb_checks.py`, replaced on every run): `schema` (`board-findings/1`), `ruleset`, `plugin_version`, `created_at`, `note`, `not_computed`, and `boards`, one entry per board with `board`, `build_id`, `build_no`, `completeness`, `count`, `by_severity`, `waived`, `findings`, `finding_inputs` (evidence hash → the inputs it was computed from). Each finding also has `waived` and `waiver_id`. The viewer shows `findings.json` in place of the build's own findings when its `build_id` matches the latest build.

## 7. User records

These CSVs are written by engineers (through tools), not by the review. Read them; don't change them.

- `waivers.csv`: `waiver_id, bundle_id, rule, subject_key, evidence_hash, reason, waived_by_name, waived_at, revoked_at, revoked_by_name`. A waiver applies to a finding with the same `evidence_hash`, or failing that the same `subject_key`. Rows with `revoked_at` set don't apply.
- `signoffs.csv`: `signoff_id, build_id, signed_by_name, signed_at, note`.
- `net_annotations.csv`: engineer-confirmed notes on nets (`kind`, `end_pins`, `members`, `label`, who and when, `revoked_at`). `pcb_graph.py` copies confirmed PCB-trace coils onto `nets[].pcb_inductor`.

## 8. Writing a reader or a writer

- **Reader:** load the array, keep the highest `build_no` per `graph.board`, use the core, ignore unknown fields and extensions.
- **Writer of a new build:** append to the array with the next `build_no`; never rewrite earlier builds. Keep ids `C::<label>` and `N::<name>`. Use `null` for absent values.
- **New domain:** keep the core meanings, put domain data under `graph.ext.<your domain>`, set `graph.domain`, and add a section to this page.
- **Findings from your own rules:** write your own file next to `builds.json` in the finding shape above, so existing waivers and the viewer can use it.
