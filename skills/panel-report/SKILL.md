---
name: panel-report
description: Stage 5 of a panel design review. Use when the user says "write up the review", "make the report for the build engineer", "/panel-report", or after the checks are done. Produces a tabbed Claude Doc of the findings in the chat, plus the build/test pack, design-checks CSV and graph viewer saved to the job folder.
---

# Panel review: report

Load the `panel-review` skill first if it is not already loaded. Layout: `references/report-layout.md`. Load the docs skill before creating the doc.

## Steps

1. **Build the file outputs**: `scripts/run_all.py --job <folder> outputs`. This writes to `_panel-review/deliver/`:
   - `design_checks.csv`: every finding (panel, severity, category, rule, basis, message, status),
   - `build_test_pack.xlsx`: wire list, continuity by net, I/O checkout, field wiring list, power-up and E-stop procedure per panel, with expected faults noted,
   - `panel_graph_viewer.html`: single-file viewer of devices, wires, nets and findings,
   - `<panel>_devices/wires/nets.csv`, `load_budget.csv`, field-wiring comparison CSVs.
   Commit them to the job folder if the scripts ran in the cloud.

2. **Create the Claude Doc** following `references/report-layout.md`: title "<Job> – Pre-Build Design Review", skeleton first, then tabs filled from `all_findings.json` and findings_manual.json. Write for the build engineer: each must-fix item says what is wrong, where (panel, sheet/zone, tags), why (rule or datasheet with doc number and page), and what to do. Use a Status dropdown on each item.

   The doc always has a "Markups and revisions" section (see layout), including when none were found.

3. **Check the doc.** Read it back once: every error/warning from the findings appears exactly once, every item has evidence, no tool or file jargon in the body, numbers match the CSV.

4. **Save a pointer.** Add the doc link and a one-paragraph summary to `_panel-review/README.md` in the job folder, with the date, drawing revisions reviewed and the counts by severity.

5. **Hand over** in two or three lines: the doc link, where the files are, how many must-fix items, and the questions for the designer. Offer the board graph viewer in one line ("say *open the board graph viewer* to see this job next to the other boards"); run the `board-viewer` skill if the user says yes.

## Re-runs

When a new drawing revision arrives: update job.json (file names, revision), re-run graph → checks → outputs, keep findings_manual.json but re-confirm each item against the new sheets, and add a "Changes since rev X" tab rather than rewriting the doc.
