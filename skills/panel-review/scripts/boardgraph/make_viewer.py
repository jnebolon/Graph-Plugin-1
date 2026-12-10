"""Build board_graph_viewer.html with the latest build of each board embedded.
usage: python -I make_viewer.py <template.html> <out.html> <bundle_dir> [...]

When a bundle has board-graph/findings.json (pcb_checks.py) for the same build, its findings are shown
in place of the build's own erc.findings. When it has a datasheet index (job.json "datasheet_index", default
datasheets.csv: part_number, doc_number, file, status), each component whose part number is listed (ignoring
case, spaces and hyphens; job.json "pn_aliases" also apply) gets its documents, with a link to the file when
it is in the bundle's specs/ folder. With a document link template (--datasheet-url, or job.json "datasheet_url",
e.g. "https://library.example.com/docs/{doc}"; {doc_id} takes the index's optional doc_id column), each
document also links to the library, so the link works from
any copy of the viewer. builds.json is only read."""
import csv, json, os, re, sys
from pathlib import Path
from urllib.parse import quote
csv.field_size_limit(10**9)
KEEP_EXT_PANEL = ("wires",)

FINDING_KEYS = ("rule", "severity", "detail", "ref", "refs", "net", "wire", "lib_ref", "mpn", "bom_line", "subject_key", "evidence_hash",
                "status", "category")

def norm_pn(s):
    return re.sub(r"[\s\-]", "", str(s or "")).upper()

def datasheet_index(bd, out_dir, url_tpl=None):
    """{normalised part number: [{"doc", "file", "status", "href"}]} from the bundle's datasheet index, or {}."""
    try:
        job = json.loads((bd / "job.json").read_text(encoding="utf-8")) if (bd / "job.json").exists() else {}
    except ValueError:
        job = {}
    f = bd / job.get("datasheet_index", "datasheets.csv")
    url_tpl = url_tpl or job.get("datasheet_url")
    if not f.is_file():
        return {}
    idx = {}
    for r in csv.DictReader(f.open(encoding="utf-8-sig")):
        pn, fn = (r.get("part_number") or "").strip(), (r.get("file") or "").strip()
        if not pn:
            continue
        local = bd / "specs" / fn if fn else None
        href = quote(Path(os.path.relpath(local, out_dir)).as_posix()) if local and local.is_file() else None
        doc = (r.get("doc_number") or "").strip()
        doc_id = (r.get("doc_id") or "").strip()
        url = None
        if url_tpl and (doc or doc_id) and not ("{doc}" in url_tpl and not doc) and not ("{doc_id}" in url_tpl and not doc_id):
            url = url_tpl.replace("{doc_id}", quote(doc_id)).replace("{doc}", quote(doc))
        idx.setdefault(norm_pn(pn), []).append({"doc": doc, "file": fn, "status": (r.get("status") or "").strip(),
                                                "href": href, "url": url})
    for bom_pn, lib_pn in (job.get("pn_aliases") or {}).items():
        if norm_pn(lib_pn) in idx and norm_pn(bom_pn) not in idx:
            idx[norm_pn(bom_pn)] = idx[norm_pn(lib_pn)]
    return idx

def slim(b, waivers, checked=None, ds=None):
    g = b["graph"]
    keep = {k: g.get(k) for k in ("domain", "board", "build", "schema_version", "mode", "components", "pins", "nets", "summary")}
    if ds:
        keep["components"] = [dict(c, datasheets=ds[norm_pn(c.get("part_number"))]) if norm_pn(c.get("part_number")) in ds else c
                              for c in keep["components"] or []]
    fs = checked["findings"] if checked else (g.get("erc") or {}).get("findings", [])
    keep["erc"] = {"findings": [{k: v for k, v in f.items() if k in FINDING_KEYS} for f in fs]}
    if checked:
        keep["erc"]["source"] = f"{checked.get('ruleset')} ({checked.get('created_at')})"
    if g.get("ext", {}).get("panel"):
        keep["ext"] = {"panel": {k: g["ext"]["panel"][k] for k in KEEP_EXT_PANEL}}
    keep["domain"] = keep["domain"] or "pcb"
    return {"build_id": b["build_id"], "build_no": b["build_no"], "schema_version": b.get("schema_version"), "graph": keep,
            "waivers": [{"subject_key": w["subject_key"], "evidence_hash": w["evidence_hash"]} for w in waivers]}

def main(tpl, out, bundles, datasheet_url=None):
    boards = []
    for bd in (Path(x).resolve() for x in bundles):
        builds = json.loads((bd / "board-graph" / "builds.json").read_text(encoding="utf-8"))
        wp = bd / "board-graph" / "waivers.csv"
        wv = [w for w in csv.DictReader(wp.open(encoding="utf-8")) if not w.get("revoked_at")] if wp.exists() and wp.stat().st_size else []
        fp = bd / "board-graph" / "findings.json"
        checked = {}
        if fp.exists():
            fd = json.loads(fp.read_text(encoding="utf-8"))
            checked = {x["build_id"]: dict(x, ruleset=fd.get("ruleset"), created_at=fd.get("created_at")) for x in fd.get("boards", [])}
        last = {}
        for b in builds:
            if b["build_no"] >= last.get(b["graph"]["board"], {"build_no": -1})["build_no"]:
                last[b["graph"]["board"]] = b
        ds = datasheet_index(bd, Path(out).resolve().parent, datasheet_url)
        boards += [slim(b, wv, checked.get(b["build_id"]), ds) for b in last.values()]
    data = json.dumps(boards, separators=(",", ":"), ensure_ascii=False).replace("</", "<\\/")
    Path(out).write_text(Path(tpl).read_text(encoding="utf-8").replace("__DATA__", data), encoding="utf-8")
    print(out, len(boards), "boards", Path(out).stat().st_size, "bytes")

if __name__ == "__main__":
    a = sys.argv[1:]
    url = None
    if "--datasheet-url" in a:
        i = a.index("--datasheet-url"); url = a[i + 1]; del a[i:i + 2]
    main(a[0], a[1], a[2:], url)
