# Report layout: tabbed Claude Doc

Audience: the engineer in charge of the build. They will use it to raise questions with the designer, mark up the drawings, and plan FAT. Write plainly: what is wrong, where, why, what to do. No tool names, script names or file paths in the body.

Load the docs skill before creating the doc and read its guide on tabs (`guide` topic `tabs`). Create the doc skeleton first (title, byline, date, one pending block per section of the first tab), then add the tabs, then fill them two to four sections per call.

## Title

`<Job> – Pre-Build Design Review` with date, drawing number and revisions reviewed.

## Tabs

1. **Summary**
   - One paragraph: what was reviewed (panels, revisions, documents, datasheets), how (graph of every wire, datasheet values with doc numbers, rendered-sheet confirmation), headline result.
   - One line on markups: "Checked N pages for markups and revision clouds: none found" or "found X; Y still open".
   - Counts by severity per panel (small table, or a live chart over the counts).
   - **Must fix before build**: numbered list of every error, one line each with its ID (S1, F2, P3 …) linking to its tab.
   - **Open decisions** (O1 …): items that need the designer's or user's intent, each with the question to ask.

2. **Safety & logic** (S1 …): E-stop coverage, restart on reset, safety relay wiring and feedback, network-only stops, logic faults.
3. **Field interfaces** (F1 …): every device-interface finding from the manuals.
4. **Protection & loads** (P1 …): breaker and contact loads, wire gauge vs protection, SCCR, selectivity, supply budget, heat.
5. **Drawings & BOM** (D1 …): starts with a **Markups and revisions** section: what was scanned (documents, pages, kinds of marks), what was found and how each was resolved (incorporated / still open / dismissed and why), revision blocks and any document that refers to an older revision. If nothing was found, say so in one sentence. Then signal-name collisions, description swaps, duplicate pins, terminal and accessory counts, field-wiring document revision, wire numbers.
6. **Confirm at FAT** (C1 …): review items that can only be settled by test or by reading the delivered device; tie each to a step in the build/test pack.
7. **Checked and passed**: short list of what was checked and found fine (gives the reader confidence in coverage).
8. **Files & method**: where the build/test pack, design-checks CSV and viewer are in the job folder; datasheets used (doc numbers); limits of the review (sheets not graph-checked, missing datasheets, estimates).

## Item format

For each finding in tabs 2-6, a short block:

- **ID and title** (e.g. "F1 · P-06 metering pump run input"), panel(s).
- **Status** dropdown: Open / Fixed in drawing / Accepted as is / Asked designer. Use one shared enum for the doc.
- **Issue**: one or two sentences.
- **Evidence**: sheet/zone and tags; datasheet doc number and page; code clause if any.
- **Action**: what to change or ask.

Group the same fault across sister panels into one item that names both panels. Keep info findings out of tabs 2-6 except where they explain an error.

## After writing

Read the doc back once: every error and warning appears once, counts match the CSV, every item has evidence. Give the user the link in one line.
