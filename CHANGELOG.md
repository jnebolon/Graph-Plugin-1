# Changelog

## 0.2.0 — 2026-11-24
- Markup scan of every job PDF (annotations, revision clouds and triangles, pen strokes, off-palette colour, scanned pages, hidden layers, markup words, revision blocks); always reported, including "none found".
- Hard-coded job data moved to job.json / parts.json; job-specific prose findings moved to findings_manual.json.
- Loads keyed by part number (fixes a relay on one panel taking another panel's safety-relay load).
- Regression: first reference job reproduces all 174 original findings; 180 with the markup scan.
