---
name: panel-parts
description: Stage 2 of a panel design review. Use when the user says "get the datasheets", "fix the part numbers", "the datasheets are uploaded", "/panel-parts", or after panel-setup. Downloads missing datasheets, hands them over for upload to PDF Swallow, fixes the part numbers PDF Swallow assigned, and builds the per-job parts.json of datasheet facts.
---

# Panel review: datasheets and part numbers

Load the `panel-review` skill first if it is not already loaded. Vendor patterns and the part-number fixing guide are in `references/datasheets.md` of that skill.

## A. Gather missing datasheets

1. Read `_panel-review/work/parts_needed.csv`. Work on status MISSING first; accessories only if the user wants them.
2. For each supplier, find the datasheet (and the installation/user manual for anything with a control or field interface: drives, pumps, analysers, valves, safety relays). Use the vendor patterns in `references/datasheets.md`; otherwise web search `"<part number>" datasheet filetype:pdf` and prefer the manufacturer's own site.
3. Download in the in-app browser (the vendor site needs a real browser session). Save into `<job>/specs/` with names `<Vendor>_<PN>_<doctype>.pdf`. Keep `specs/manifest.csv`: vendor, part_number, save_as, url, status.
4. Check each PDF is the right variant (order code, voltage, frequency) before keeping it. Note distributor mirrors and draft/unreleased watermarks in the manifest.
5. **Ask** the user to upload `specs/` to PDF Swallow through its web interface (the connector instructions give the address), and to tell you when ingestion has finished. List anything you could not find so they can chase it with the designer or vendor. Stop here until they answer.

## B. Fix part numbers in PDF Swallow

When the user says the uploads are processed:

1. `list_documents` (newest first) and `ingestion_status` to get the new doc numbers. Match each to a manifest row by file name.
2. For each new document: `list_part_numbers`, then `scan_document_part_numbers` to see candidates. Compare with the manifest part number and the exact BOM ident.
3. Fix, following `references/datasheets.md`:
   - `assign_part_numbers` (manual) with the exact BOM ident, every ordering variant the document really covers, and a note naming the source page.
   - `set_primary_part_number` to the BOM ident.
   - `remove_part_numbers` for junk the extractor promoted (connector types like RJ45, standards like UL61010-2-201, internal drawing codes, other vendors' parts in compatibility tables).
   Work hard on prefixes and suffixes the extractor drops (e.g. series prefixes, option codes). Search the document text for the full code before giving up.
4. Re-check with `check_bom` on the BOM part numbers. check_bom does not see part numbers assigned by hand (known limitation); confirm those with `list_documents` (`part_number` filter) instead. Call `report_issue` only if `list_documents` does not find them either.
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

- `specs/` with manifest, documents in PDF Swallow with correct primary part numbers, `datasheets.csv`, `parts.json`, `job.json` updated with aliases and tag_loads.
