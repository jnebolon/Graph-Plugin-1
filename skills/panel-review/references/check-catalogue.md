# Check catalogue

## Computed checks

### Wiring rules (checks.py)

| Rule | What | Basis |
|---|---|---|
| breaker_rating_mismatch | drawn rating vs BOM part rating / adjustable range | BOM, parts.json |
| gauge_vs_ocpd | wire gauge vs the largest breaker protecting its net (propagated through contacts and fuse terminals, never into return nets) | UL 508A Table 28.1 / 43; NFPA 79 Table 14.4. Limits AWG 20:5 18:7 16:10 14:15 12:20 10:30 8:40 6:55 A |
| line_side_tap | conductors from the disconnect protected only by the feeder | UL 508A feeder taps |
| terminal_wire_range | wire gauge vs terminal / device AWG range; drawing notes | parts.json awg_range; job.json terminal_notes |
| conductors_per_point | wires per terminal point vs clamp points / device max conductors | parts.json clamp_points, max_conductors |
| egc_size | field-device ground vs its supply protection | NEC 250.122 |
| colour_vs_role | conductor colour vs net role (PE, N, L, 0 V, +24 V); green-yellow only on PE | job.json colours; NEC 250.119, NFPA 79 13.2 |
| dc0v_pe_same_net, dc0v_pe_bond | 0 V bonded to PE: once, deliberately | NFPA 79 9.4.3, PELV practice |
| ac_dc_mixed | net reachable from both AC feed and DC supply | — |
| coil_return, coil_drive | relay A2 on 0 V; A1 has a traced source | — |
| io_shorted_to_supply, io_unpowered, io_terminal_only | PLC channel wiring sanity | — |
| return_smaller_than_supply | 0 V feed thinner than +24 V feed | — |
| duplicate_wire_number | one number on separate wires | — |
| psu_budget | electronic-breaker trip settings vs supply rating | parts.json capacity_a |

### Datasheet loads (dschecks.py)

| Rule | What |
|---|---|
| breaker_load | AC breaker vs drawn FLA downstream; >80 % = warning (continuous load at 125 %) |
| contact_rating | relay contacts switching AC loads vs contact rating; motor loads flagged if no HP rating |
| panel_fla | drawn FLAs vs nameplate |
| supply_voltage | DC-only devices reaching the AC domain |
| coil_voltage, do_channel, do_module_load | coil supply type; coils per output; output module current limits |
| ptcb_load | steady DC load per electronic breaker |
| actuator_load | transient loads stroking together behind one breaker |
| psu_load | steady and peak load per supply |
| loop_budget | 2-wire 4-20 mA voltage at the transmitter vs its minimum |

### Design review (review.py)

| Rule | What | Basis |
|---|---|---|
| sccr | lowest power-circuit component rating vs nameplate | UL 508A SB4 (defaults SB4.1) |
| ac_selectivity | downstream breaker magnetic band vs main breaker instantaneous threshold | breaker curves B/C/D/K/Z |
| dc_selectivity | supply boost current ≥ 2 × largest electronic-breaker setting | parts.json |
| ptcb_in_minus | electronic-breaker IN- bridging | maker's instructions |
| heat_load | internal heat vs enclosure cooling | parts.json heat_w, supply losses |
| terminal_count, accessories | BOM quantities vs drawn positions; required sockets/RTBs | parts.json requires |
| controller_limits | local modules, backplane current | parts.json |
| ai_series | analog commons left open on single-ended modules | parts.json common_minus |
| psr_reset_wiring, psr_feedback | safety relay start circuit; force-guided feedback of the bus relay | safety relay manual; ISO 13849 |
| shields | single-point shield grounding | — |
| branch_protection | UL 1077 devices on AC branch circuits | UL 508A 31 |
| signal_name_collision | E3 signal names on separate circuits (DI = error, 0 V = review) | E3 netlist semantics |

### Logic and hygiene (deep.py)

| Rule | What |
|---|---|
| estop_not_covering | actuator relays on output modules whose field power is not switched by the safety relay |
| restart_on_reset | loads re-energised by the bus relay on E-stop reset; motors without own run contact | NFPA 79 9.2.5.4, ISO 13850 |
| contact_min_load | relays with a minimum contact load switching signal-level inputs |
| coil_suppression | PLC-driven coils with no built-in suppression |
| unlabelled_output, coil_not_driven, contacts_unused, di_unwired, valve_feedback | logic hygiene |
| pe_bonding, pe_via_rail | PE bonding by wire; GND levels relying on the DIN rail |
| bundled_ampacity | continuous load vs 75 °C ampacity with bundle derating | NEC 310.15(C)(1), 310.16 |
| spares | I/O, slots and breaker channels spare |
| wire_number_gaps | retired wire numbers |
| breaker_diff, structure_diff, terminal_family_diff | sister-panel comparison by function |

### Markups (markups.py)

| Rule | What |
|---|---|
| markups | every job PDF scanned for PDF comments/ink/stamps, revision clouds, revision triangles, freehand strokes, off-palette colours, scanned or pasted images, hidden layers, markup words; info "found none" or review with the list |
| revision_block | revision rows per document; warning when the highest revision differs from job.json, or a document refers to an older schematic/BOM revision |

Crops of every hit and six-page contact sheets go to `work/markups/`. Detection limits: handwriting on a scanned page is found only as "scanned page"; marks in the drawing's own colours and line style look like the drawing. Hence the visual skim and the question to the user.

## Manual checks (findings_manual.json)

Work through each; write a finding for each problem, and an info finding for important passes.

**Field interfaces** — for every field device the panel drives or reads:
- the terminal exists (run, stop, enable, fault, alarm, analog in/out, pulse);
- signal type: dry contact, sourcing/sinking DC, AC, 2-wire loop, active 4-20 mA, its voltage and current;
- logic sense (closed = run or closed = stop; NO or NC for fail-safe);
- what the device does on power return (auto-restart?);
- supply voltage and frequency of the ordered variant;
- the drawing's FLA vs the nameplate data;
- analog output load vs the device's input impedance;
- option codes needed for what the drawing uses (comms, analog output, remote start).

**Safety circuit**: safety relay mode and switch setting, reset/start wiring vs the manual's example, enabling-path ratings vs loads, feedback of external contactors, status output to the PLC, what the E-stop de-energises and what it does not (network-only drives, separate supplies).

**Protection and supply**: incoming feeder OCPD and conductor size for the FLA; disconnect SCCR conditions (fuse class); UL 489 vs 1077 per circuit; SPD type and placement; nameplate (voltage, FLA, largest motor FLA, SCCR, enclosure type).

**PLC**: input type vs field device (sinking/sourcing, 3-wire sensors), analog module series (single-ended vs differential), output clamp for inductive loads, end caps and terminal blocks in the BOM, spare capacity.

**Comms**: RS-485 termination and bias, shield grounding, Ethernet devices and their comms-loss action, outdoor/UV-rated cable for field runs.

**Markups**: read each hit and the contact sheets; transcribe, classify (change / question / comment / dismiss), check whether the drawing reflects it; ask about redlines outside the PDFs.

**Drawing and documents**: descriptions swapped between sheets, duplicate pin names, BOM vs drawing vs equipment list (models, options), field-wiring documents from older revisions, lifecycle status of long-lead parts.

Each manual finding: cite sheet/zone and doc number/page.
