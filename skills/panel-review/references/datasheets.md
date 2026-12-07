# Datasheets: finding, downloading, indexing

## What to collect per part

- Breakers, supplies, relays, terminals, PLC modules: the product data sheet (ratings, wire range, approvals).
- Anything with a control or field interface (drives, pumps, valves/actuators, analysers, packaged units, safety relays, HMIs): the **installation or user manual** too. The terminal diagram and its notes are where interface faults show up.
- PLC families: the technical data document (module currents, heat) and the installation instructions (wiring diagrams, single-ended vs differential).

Confirm the exact order code on the document. Families often have a voltage or frequency variant (e.g. a 230 V / 50 Hz pump sheet when the panel feeds 120 V / 60 Hz).

## Which parts need one

- **Panels:** every BOM part the checks use.
- **Boards:** active parts are required: ICs, connectors, diodes, LEDs, crystals and everything else. Resistors, capacitors, ferrite beads (`R`, `C`, `FB`), test points, fiducials, mounting holes and the bare board are optional: listed, fetched only when the user asks. `ds_coverage.py` decides by designator prefix; job.json `datasheet_need` changes the prefixes (`references/job-config.md`).

## Is it the right datasheet?

A datasheet, downloaded or already in PDF Swallow, counts for a BOM part only with one of these verdicts (`scripts/ds_verify.py` applies them to a PDF; apply the same rules by hand when reading a document in PDF Swallow):

| Verdict | Meaning | Action |
|---|---|---|
| `exact` | The full ordering code appears on page 1–2 or an ordering page. | Keep. |
| `decoded` | The family or series name appears there, and an ordering-code or part-numbering page of the same family accounts for every remaining part of the code (package, value, tolerance, temperature, packing). | Keep; note the ordering page. |
| `family-only` | The family name appears, but nothing explains the suffix. | Ask the user. |
| `wrong` | The document is about another part: a different model of the family (QX32A105 for a QX32A115), or the code appears only as a mention (a related-parts table, an application note recommending it, a table of contents). | Drop; find the right one. |
| `unreadable` | No text layer (a scan). | Read the ordering page by eye. |

- **Datasheets are often filed under the family name.** BOMs carry full ordering codes, and the library files most datasheets under a family or series name (`STM32F401RB`, `LT1994`, `FH19C`), or under a file name with no part number at all. Before calling a part missing, search by its family stems as well as its full code (`ds_coverage.py --stems`).
- **PDF Swallow's "found" is a claim.** A library match counts as covered without checking only when the document's own primary part number equals the BOM part number, ignoring case, spaces and hyphens. Every other match (content, filename, another variant) is checked by these rules first. A wrong datasheet poisons every later check.
- **Decoding by hand.** Find the ordering-code page ("Ordering information", "Part numbering", "Global part number", "Options and part identification", "Orderable part number"). Split the code at letter/digit changes and separators. Each piece after the family name should be defined there ("R = 64 pins", "T: 3k pcs / reel", "07 = 7 inch reel"). A value piece (`4K99`, `4R7`, `12.000`) is covered by the page's value rule ("letter R/K/M is the decimal point").
- **Note on the manifest:** preliminary, advance-information, draft and not-recommended-for-new-designs markings, and the document revision or date.
- **Distributor codes are hints.** A supplier part number in the BOM (a distributor's code) helps find the manufacturer's product page. Download from the manufacturer.

## Downloading

Vendor sites usually need a real browser session. Use the in-app browser:

1. Open the vendor's product page (this also clears any cookie banner; choose the most privacy-preserving option).
2. In the page, `fetch()` the PDF URL from the same origin and save it with a blob link (`<a download="<name>.pdf">`). Downloads may land as temporary files; match them back to names by size.
3. Move the files into `<job>/specs/` and record each in `specs/manifest.csv` (vendor, part_number, save_as, url, status).

Downloading counts as an action to confirm with the user once per batch: say how many files, from which sites.

### Vendor patterns that worked

- **Phoenix Contact**: product id is base64 of the part number.
  - downloads list (JSON): `https://www.phoenixcontact.com/product/product/api/v1/<base64(PN)>/downloads?_realm=us&_locale=en-US`
  - product data PDF: `https://www.phoenixcontact.com/product/pdf/api/v1/<base64(PN)>?_realm=us&_locale=en-US&blocks=commercial-data,technical-data,drawings,approvals,classifications,environmental-compliance-data`
- **Rockwell Automation**: `https://literature.rockwellautomation.com/idc/groups/literature/documents/<td|in|um>/<pub>-en-p.pdf` (technical data `td`, installation `in`, user manual `um`). Publication numbers are on the product page.
- **Siemens**: `https://tableeditor.cicservice.siemens.com/teddatasheet/?format=PDF&mlfbs=<PN>&language=en&caller=documentservice`
- **Eaton, IDEC, ifm, Klemsan, Bussmann and most others**: product page → Downloads. Search `"<PN>" datasheet filetype:pdf` and prefer the manufacturer's domain over distributor mirrors.

Note distributor mirrors and "draft/unreleased" watermarks in the manifest; replace them later if possible.

## Uploading

The user uploads to PDF Swallow through its web interface (drag and drop; the connector's instructions give the address). Ask them to upload `specs/` and tell you when ingestion has finished. Check with `ingestion_status` and `list_documents`.

## Fixing part numbers

PDF Swallow extracts part numbers automatically. Typical errors seen:

- prefixes or suffixes dropped (`HG4G-VCXT22MF-B` stored as `VCXT22MF-B`; `OPT-2-ETHEG-IN` without `OPT-2-`);
- junk promoted to primary: connector names (`RJ45`), standards (`UL61010-2-201`), certificate numbers (`DEMKO15ATEX`), internal drawing or software codes (`SY21`, `HGDATA01`), other vendors' parts from compatibility tables (`CPU1212C`), ratings (`GMA15A`, `IP20-rated`);
- one manual covering many variants, with the wrong one chosen as primary.

Procedure per document:

1. `list_part_numbers` and `scan_document_part_numbers` (candidates with context).
2. `search` the document text for the BOM ident and its variants to confirm they appear.
3. `assign_part_numbers` (manual) with the exact BOM ident and the real ordering variants; put the source page in the note.
4. `set_primary_part_number` to the BOM ident.
5. `remove_part_numbers` for junk.
6. `check_bom` with the BOM idents to confirm. check_bom ignores part numbers assigned by hand, so confirm those with `list_documents` (`part_number` filter); report with `report_issue` only if that fails too.

Manual part numbers persist across reprocessing.

## Reading values

`search` with a `document_id` filter for the parameter ("rated current", "wire range", "SCCR", "terminal assignment"), then `get_source_context` on the page to read it in order. Use `get_element` for full tables. Record value, doc number and page in parts.json. If a value is only in a picture (terminal drawings), say so; ask the user to read it from the PDF if the page image will not load, and report the image problem with `report_issue`.
