---
name: panel-parts
description: Stage 2 of a panel design review. Use when the user says "get the datasheets", "fix the part numbers", "the datasheets are uploaded", "/panel-parts", or after panel-setup. Checks what PDF Swallow really covers, downloads and verifies the missing datasheets, hands them over for upload, fixes the part numbers PDF Swallow assigned, and builds the per-job parts.json of datasheet facts.
---

# Panel review: datasheets and part numbers

Load the `panel-review` skill first if it is not already loaded. Vendor patterns and the part-number fixing guide are in `references/datasheets.md` of that skill.

## A. Check coverage, then find and verify missing datasheets

Which parts need a datasheet: every panel BOM part; on boards, active parts (ICs, connectors, diodes, LEDs, crystals and everything else) are required, and resistors, capacitors, ferrite beads, test points, fiducials, mounting holes and the bare board are optional (listed, fetched only when the user asks). A datasheet is the right one only by the verdict rules in `references/datasheets.md` ("Is it the right datasheet?").

1. **Coverage.** Collect every BOM part number (panel BOMs and board BOMs; `bom_parts.py` lists them in `parts_needed.csv`).
   - Call `check_bom` with all of them (a JSON array of `{"ipn": "<part number>"}`). Save its reply, as returned, to `_panel-review/work/check_bom.json`; for several calls, save a list of the replies.
   - For each part it reports missing, call `list_documents` with `part_number`, then with `filename`, using the full part number. Save the reply texts to `_panel-review/work/list_documents.json` as `{"<part number>": ["<reply>", ...]}`.
   - Run `scripts/ds_coverage.py --job <folder> --stems`. For every part still `missing` it prints family stems, longest first (`LT1994CMS8#PBF` gives `LT1994CMS8`, `LT1994`). A miss on the full code says how the document is filed, not whether the library has it. For each stem in turn, call `list_documents` with `part_number=<stem>` and then `filename=<stem>`, and stop at the first stem that finds something. Save every reply under the BOM part number in `list_documents.json`. A family hit comes out as `check`, never `covered`.
   - Run `scripts/ds_coverage.py --job <folder>` again. It writes `_panel-review/work/datasheet_status.csv`: one row per part with `need` (required / optional), `library` (covered / check / missing / unchecked), the matched documents and the library's own primary part number. Only a document whose primary part number equals the BOM part number counts as `covered`. Only parts still `missing` after the stem search go to step 3.
2. **Confirm `check` rows in PDF Swallow.** A content, filename or variant match is a claim, not a fact. For each `check` row, `search` with that `document_id` for the exact BOM code, then for the ordering-code or part-numbering page, and read it with `get_source_context`. Apply the verdicts: `exact` or `decoded` counts as covered (fix the document's part numbers in section B); `family-only` goes to the user; `wrong` means the part is still missing. Record the verdict and page in the `library` and `match_method` columns of `datasheet_status.csv`.
3. **Find, download and verify the `required` + `missing` parts.** For anything with a control or field interface (drives, pumps, analysers, valves, safety relays), get the installation or user manual too.
   - Look on the manufacturer's site first. The BOM's supplier part number (a distributor code such as a Digi-Key number) is a hint for finding the manufacturer's product page, not a source. Then try the vendor patterns in `references/datasheets.md`, then a web search for `"<part number>" datasheet filetype:pdf`, preferring the manufacturer's domain.
   - Download in the in-app browser when the site needs a real browser session. Save into `<job>/specs/` as `<Vendor>_<PN>_<doctype>.pdf`, and keep `specs/manifest.csv` (vendor, part_number, save_as, url, status).
   - Run `scripts/ds_verify.py --manifest <job>/specs/manifest.csv`. It writes `verdict` and `evidence` into the manifest. Keep `exact` and `decoded`. Show the user each `family-only` document with its evidence and ask whether to keep it. Drop `wrong` and look again. For `unreadable` (a scan), read the ordering page by eye. Note any preliminary, draft or not-recommended marking it reports.
4. **Hand over.** Show a short table: part, verdict, file, source. **Ask** the user to upload `specs/` to PDF Swallow through its web interface (the connector instructions give the address), and to tell you when ingestion has finished. List the required parts you could not find, so they can chase them with the designer or vendor. List the optional parts in one line, offering to fetch them. Stop here until they answer.

## B. Fix part numbers in PDF Swallow

When the user says the uploads are processed:

1. `list_documents` (newest first) and `ingestion_status` to get the new doc numbers. Match each to a manifest row by file name.
2. For each new document: `list_part_numbers`, then `scan_document_part_numbers` to see candidates. Compare with the manifest part number and the exact BOM ident.
3. Fix, following `references/datasheets.md`:
   - `assign_part_numbers` (manual) with the exact BOM ident, every ordering variant the document really covers, and a note naming the source page.
   - `set_primary_part_number` to the BOM ident.
   - `remove_part_numbers` for junk the extractor promoted (connector types like RJ45, standards like UL61010-2-201, internal drawing codes, other vendors' parts in compatibility tables).
   Work hard on prefixes and suffixes the extractor drops (e.g. series prefixes, option codes). Search the document text for the full code before giving up.
4. Re-check with the section A rules: `check_bom` on the BOM part numbers, saved to `check_bom.json`, with `list_documents` confirmations, then `ds_coverage.py`. check_bom does not see part numbers assigned by hand (known limitation), so confirm those with `list_documents` (`part_number` filter). A part counts as covered only when the document's primary part number is the BOM part number; any other match is checked by the verdict rules. Call `report_issue` only if `list_documents` does not find a hand-assigned part number either.
5. Update `datasheets.csv` (part_number, doc_number, file, status) for every BOM part number and equipment model, including aliases (BOM ident written without a hyphen, etc.). Record aliases in job.json `pn_aliases`.

## C. Build parts.json (datasheet facts)

For every part the checks use, read the values in PDF Swallow (`search` with `document_id`, then `get_source_context` for the page) and write them into `<job>/parts.json` using the schema in `references/job-config.md`:

- breakers: rating (or pattern with rating group), curve, listing (UL 489 / UL 1077), SCCR, wire range, adjustable range for electronic breakers;
- power supplies: capacity, boost current, efficiency;
- relays: coil voltage and current, contact rating, motor rating yes/no, minimum contact load, built-in suppression, force-guided, required socket;
- PLC: module currents (MOD/SA or backplane), channels, input current, output limits, analog input impedance, single-ended vs differential, heat;
- terminals: AWG range, clamp points, fuse rating, DC-feed variant;
- DC loads of every powered device, transient loads (actuators), 2-wire loop minimum voltage and current;
- disconnect: wire range, conductors per terminal, SCCR conditions.

Every entry gets `doc`: "<doc number> <title> p<page>: <the facts>". Mark guesses with `"estimate": true`.

Field devices not in the panel BOM (instruments, actuators, pumps) are mapped by tag pattern in job.json `tag_loads`, pointing at a parts.json entry.

**Ask** the user to review parts.json in a compact table (part, kind, key values, doc) before the checks run. Corrections go straight into the file.

## Output

- `_panel-review/work/datasheet_status.csv`, `specs/` with a manifest carrying verdicts, documents in PDF Swallow with correct primary part numbers, `datasheets.csv`, `parts.json`, `job.json` updated with aliases and tag_loads.
