# Lessons from the first job

What went wrong on the first review (two sister panels, E3.series, about 40 sheets) and what the method now does about it.

| Mis-step | Effect | Now |
|---|---|---|
| Nets joined by E3 signal name | Separate DI inputs merged; breakers looked paralleled; actuator loads counted twice | Physical nets only; shared names are reported as a drawing finding |
| Off-page arrows paired by zone first | Two valve limit switches merged | Pair by the remote `DEV:PIN` label first |
| A drawing note ("incoming connections accept 8-1 AWG") applied to all disconnect terminals | False gauge errors on the load side | Notes carry the pins they apply to; the datasheet range covers the rest; the real fault was two conductors in a one-conductor box terminal |
| Untagged contact given the nearest tag | "ATS FAULT" attributed to a level switch / UV unit | Odd device/pin pairs are checked on the rendered sheet |
| Ampacity check assigned a breaker's whole load to every branch wire | Many false ampacity findings | Only conductors carrying a whole breaker or bus-relay load are checked |
| Open analog commons counted as zero | Missed finding | Loop over every channel; a missing or self-only net is open |
| Safety-relay load keyed by tag | A plain relay in the sister panel counted as the safety relay | Loads keyed by part number |
| Findings reported before looking at the sheet | Several had to be withdrawn | Render and look first |
| Datasheet for the wrong variant | 230 V / 50 Hz pump sheet used for a 120 V / 60 Hz panel | Confirm the order code; flag mismatches as findings |
| PDF Swallow auto part numbers trusted | Docs not found by BOM part number | Fix part numbers right after upload |
| Page images would not load | Terminal assignment in a picture could not be read | Ask the user to read it; report the issue |
| Work done while the job folder was disconnected | Files had to be re-synced later | Keep outputs in `_panel-review/` and commit as soon as the folder is back |

## What was most productive

- The graph plus rule checks found the wiring and load issues in minutes once nets were physical.
- Reading each field device's terminal section against what the drawing does to it found the most serious faults (inputs that do not exist, wrong signal type, inverted logic, a device with no control input).
- Asking "does it restart on reset?" and "does the E-stop really drop it?" for every load found the safety findings.
- Comparing sister panels by function found protection differences on the same circuit.
- A tabbed doc with IDs and a Status column was what the build engineer could act on.

## Second job (test drive of 0.2.0)

- **Revision clouds split into scallops.** Bluebeam/CAD P&IDs export a cloud as one tiny path per scallop, in black. The scan only looked for one closed many-arc path, so it reported "none found" while two clouds were on the P&ID. markups.py now also chains arc fragments into closed loops. Still skim every contact sheet: a scan that finds nothing is not proof.
- **check_bom misses manual part numbers.** It reported 66 of 97 parts missing when most were in the library under part numbers assigned by hand. Confirm "missing" with `list_documents`.
- **Python 3.12-only syntax broke the checks stage** on a computer with Python 3.10. Compile every script on the oldest supported Python before release.
- **Overwriting images failed in a connected folder** without delete permission (pymupdf deletes before saving). Images are now written in place.
- **Check the page you cite.** A carried-over finding cited the right document but the wrong page; re-read the page when re-using a finding on a new job.

## Pins on two nets (0.7.1)

- **A pin on two nets is always an extraction fault in the graph**, never a short: a physical terminal is one node. Either two terminals got one name (unlabelled contact ends, a label repeated on a supply's outputs) or a symbol took the wrong tag. Find which before calling it a design fault.
- **Unlabelled contacts are drawn as two boxes.** Synthetic pin names must be unique per device, not per box.
- **Captions without a tag** (`ATS FAULT`) sit above contacts in DI ladders; the nearest tag is often the next rung's. Prefer the closer caption.
- **The same tag in two systems** (`LS 101 (SYSTEM D)`, or inferred instruments on a sheet marked SYSTEM D) is two devices. Keep them apart by function or flag it.
