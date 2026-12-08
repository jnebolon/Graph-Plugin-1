---
name: panel-review
description: Pre-build design review of industrial control panel drawings (E3.series schematic PDFs plus BOMs) kept in a job folder on a connected drive. Use when the user asks to "review the panel design", "check these panel drawings before we build", "run a panel review", "check the schematic against the datasheets", or names one of the stages (/panel-setup, /panel-parts, /panel-graph, /panel-checks, /panel-report). Holds the method, the scripts and the report layout that the stage skills use.
---

# Panel design review

Check a control-panel design thoroughly before it is built: extract the schematic PDFs into a wiring graph, gather and index every datasheet in PDF Swallow, run wiring, load, protection, safety and logic checks against code rules and datasheet facts, confirm each finding on the rendered drawing, and deliver a tabbed Claude Doc for the build engineer plus a build/test pack in the job folder.

The audience is the team that will build the panel. The design usually comes from someone else (a customer or design firm), so findings are written as "what is wrong, where, why, what to do", with drawing sheet/zone and datasheet doc numbers as evidence.

## Stages

Run in order. Each stage has its own skill with the detailed steps; this file is the shared method.

| Stage | Skill | Produces |
|---|---|---|
| 1. Setup | `panel-setup` | job.json, survey of the folder, list of parts needing datasheets |
| 2. Parts | `panel-parts` | datasheets in PDF Swallow with correct part numbers, datasheets.csv, parts.json |
| 3. Graph | `panel-graph` | per-panel graph, self-check, field-wiring comparison |
| 4. Checks | `panel-checks` | all computed findings + findings_manual.json, each confirmed on the drawing |
| 5. Report | `panel-report` | tabbed Claude Doc, build/test pack, CSVs and viewer in the job folder; `board-graph/builds.json` and the board graph viewer refreshed |
| Any time | `board-viewer` | board graph viewer with this job next to the PCB boards (`<job>/board-graph/builds.json`) |

When the user asks for "the whole review", run the stages in sequence and stop at each point marked **Ask** in the stage skills. If a stage's outputs already exist in the job folder (`_panel-review/`), read them and resume at the first stage that is incomplete instead of starting over. Say which stage you are resuming.

## Where things live

- **Job folder**: the folder the user connected (or a subfolder). Holds the drawings and BOMs as supplied. Never modify the supplied files.
- **Config** (written into the job folder, reviewed by the user): `job.json`, `parts.json`, `datasheets.csv`, `findings_manual.json`. Schemas: `references/job-config.md`.
- **Work and outputs**: `<job>/_panel-review/work/` (intermediate JSON, renders) and `<job>/_panel-review/deliver/` (CSVs, viewer HTML, build/test pack).
- **Scripts**: `scripts/` next to this file. `scripts/run_all.py --job <folder> [graph|checks|outputs|all]` runs a stage. Each script reads the job folder from `--job` or the `PANEL_JOB` environment variable.
- **Datasheets**: PDF Swallow (connector). Every datasheet fact used by a check carries its 6-digit PDF Swallow doc number.

## Running the scripts

Needs Python 3.9+, `pymupdf` and `openpyxl`.

1. Prefer the user's computer: with `device_bash`, check `python3 -c "import pymupdf, openpyxl"` in the connected folder. If it works, copy `scripts/` into `<job>/_panel-review/tools/` (one-time, small) and run there, so the drawings never leave the folder.
2. If the computer has no Python or the packages cannot be installed, stage the drawings, BOMs and config files into the cloud workspace, run the scripts there with the job folder rebuilt under the working directory, then commit `_panel-review/deliver/*` and the config files back to the job folder.
3. Pick one location per job and keep it; do not edit the same config file in both places.
4. The scripts only overwrite their own outputs in place, so they do not need permission to delete files in the job folder. Ask for delete permission only if you must remove stale outputs.
5. Check the Python version first (`python3 --version`); the scripts support 3.9 and later.

## Method rules (learned the hard way)

1. **Look at the drawing before reporting.** Render the sheet or zone (`scripts/render.py <panel> <sheet> [zone]`) and read the image for every error or warning that depends on how something is drawn. Several early findings were extractor artefacts, not design faults.
2. **Physical nets only.** E3 reuses `#nnn` signal names on circuits that are not connected. Never join nets by signal name. A name shared by separate circuits is itself a finding (`signal_name_collision`), because a wire list exported from E3 will join them.
3. **Datasheet facts need a doc number.** Never use a remembered rating. Read the value in PDF Swallow (`search` with a `document_id` filter, then `get_source_context` for the page), record it in parts.json with the doc number and page. If the datasheet is missing, say so and mark the value as an estimate.
4. **Check the variant.** Datasheets often cover a family or a different voltage/frequency variant. Confirm the exact order code on the document matches the BOM before trusting a number.
5. **Drawing notes apply where they say.** A note about "incoming connections" applies to the line terminals only; check the datasheet for the rest.
6. **Interfaces are read, not computed.** For each field device the panel drives or reads, open its manual's terminal section and check: does that input/output exist, what type (dry contact, sourcing, sinking, loop-powered, active), what voltage and current, and what state means what. Record each result in findings_manual.json. This is where the most serious faults were found.
7. **Ask before guessing intent.** When a finding could be deliberate (two 0 V systems, a relay not on the E-stop, a pump with no run contact), list it as an open decision for the user instead of declaring it wrong.
8. **Look for markups and say what you found.** Scan every drawing for comments, clouds, pen marks, scanned pages and revision blocks; read each hit; ask the user when something is illegible or may live outside the PDFs. State the result in the report even when it is "none found".
9. **Report tool problems.** When PDF Swallow returns wrong part numbers, empty results on a known document, or page images that do not load, call `report_issue` with the doc number and what was expected.

Details and the full list of past mistakes: `references/lessons.md`.

## Severity

- **error**: will not work, is unsafe, or breaks a code rule as drawn. Must fix before build.
- **warning**: likely problem or code-margin issue; fix or justify.
- **review**: needs a decision or information the drawings do not contain.
- **info**: checked and passed, or context for the reader.

Every finding has: panel, severity, category, rule, message (what, where, why, what to do), evidence (sheet/zone, doc number), status (open / fixed / accepted / asked designer).

## Interaction

Use AskUserQuestion at the points the stage skills mark **Ask**. Keep questions about the design, not the tools: the user should never need to know file names or script names. Report progress in one short line per step. When waiting on the user (uploading datasheets, getting answers from the designer), say exactly what is needed and stop.

## References

- `references/job-config.md`: job.json, parts.json, datasheets.csv and findings_manual.json schemas, with examples.
- `references/e3-conventions.md`: how E3.series schematic PDFs encode wires, terminals, off-page references and signals; extractor limits.
- `references/check-catalogue.md`: every computed rule with its code basis, plus the manual checklist for findings_manual.json.
- `references/datasheets.md`: finding and downloading datasheets by vendor, uploading to PDF Swallow, fixing part numbers.
- `references/report-layout.md`: the tabbed Claude Doc layout and wording rules for the build-engineer report.
- `references/lessons.md`: mis-steps from the first job and how the method avoids them.
