---
name: panel-checks
description: Stage 4 of a panel design review. Use when the user says "run the checks", "check the design", "find logic faults", "check for markups or redlines", "/panel-checks", or after the panel graph is built. Runs the computed wiring, load, protection, safety and logic checks, reads every markup and revision cloud found on the drawings, does the manual datasheet-interface review, confirms every serious finding on the rendered drawing, and collects open decisions for the user.
---

# Panel review: checks

Load the `panel-review` skill first if it is not already loaded. Rule list and the manual checklist: `references/check-catalogue.md`.

## Steps

1. **Run the computed checks**: `scripts/run_all.py --job <folder> checks`. This writes per-panel findings and `all_findings.json` (merged with findings_manual.json if it exists).

2. **Triage the computed findings.** For every error and warning:
   - render the sheet/zone it refers to (`scripts/render.py`) and look at it;
   - confirm the fact behind it in the datasheet (`get_source_context` on the cited doc/page);
   - if it is an extractor artefact, drop it and note why in `_panel-review/work/triage.md`; if the rule itself is wrong for this job, fix the job config (parts.json, job.json) rather than the finding.
   Do not report anything you have not looked at.

3. **Markups and revisions.** The graph stage scanned every job PDF for markups (`_panel-review/work/markups.json`): PDF comments and ink, revision clouds and triangles, freehand pen strokes, off-palette colours, scanned or pasted-in images, hidden layers, markup words (DELETE, ADD, HOLD, VERIFY …), and each document's revision block.
   - Open every crop listed under `hits` and read it. Transcribe what it says, then classify it: design change (does the drawing already reflect it?), question/hold, comment, or not a markup (dismiss, with the reason).
   - Skim the contact sheets (`markups/contact_*.png`, six pages each) for anything the scan cannot detect: handwriting or clouds on scanned pages, stamps, notes in the margin. Zoom with `scripts/render.py` where something looks hand-drawn.
   - **Ask** the user for help when a markup is illegible, when a scanned page carries marks you cannot read with confidence, or when you cannot tell whether a markup was already incorporated. Show the crop and say what you can make out. Also ask whether there are redlines that live outside the PDFs (paper prints, emails, photos from site) and, if so, to add them to the folder.
   - Record each real markup in findings_manual.json (category `Markups`, rule `markup`, sheet and position, transcription, and whether the drawing reflects it). Markups that change the design are at least `review`; a markup that contradicts the drawing is a `warning` until resolved.
   - Always report the result, also when nothing was found: "Looked at N pages of M documents for markups; found none" or "found these, of which …". Revision blocks that disagree with job.json, or documents that refer to an older revision, stay as warnings.

4. **Manual interface review.** Work through the checklist in `references/check-catalogue.md` ("Manual checks"). The most important part: for every field device the panel drives or reads (pumps, drives, valves, analysers, packaged units), open its manual's terminal/wiring section and compare with what the drawing does to it. Then the safety circuit against the safety relay manual, comms (termination, shields, network-only stops), nameplate and SCCR conditions, BOM accessories, lifecycle of long-lead parts.
   Write each result to `<job>/findings_manual.json` (schema in `references/job-config.md`): severity, category, rule, message with sheet/zone and doc number/page, panels.

5. **Logic faults.** Beyond the computed logic rules, ask for each output: "If this is energised, does the thing it drives actually do what the label says?" and for each input: "What closes this contact, and is that device able to?" Typical faults: driving a voltage into a dry-contact input, inverted run/stop logic, a fault input wired to a device with no fault output, a device with no control input but a run output, loads that restart on E-stop reset, relays not dropped by the E-stop, valves whose fail-safe direction is unverified.

6. **Re-collect**: `scripts/run_all.py --job <folder> checks` again (fast) so the manual findings merge in.

7. **Ask: open decisions.** Gather findings that depend on intent (deliberate design choices, information only the designer has). Ask the user in one AskUserQuestion per group of up to four, each with the recommended answer first. Record answers in findings_manual.json (status `accepted` or a changed severity), or keep them as "ask the designer" items.

8. **Hand over**: the markup result in one line, counts by severity per panel, the must-fix list in one line each, and the open questions for the designer.

## Notes

- Sister panels: compare findings across panels; a fault in one is often in the other. The compare step reports function-level differences (same circuit, different protection).
- Keep findings_manual.json in the job folder so a later revision of the drawings can be re-checked with the same manual findings, then re-confirmed.
