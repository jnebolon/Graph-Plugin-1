"""Build board_graph_viewer.html with the latest build of each board embedded.
usage: python -I make_viewer.py <template.html> <out.html> <bundle_dir> [...]"""
import csv, json, sys
from pathlib import Path
csv.field_size_limit(10**9)
KEEP_EXT_PANEL = ("wires",)

def slim(b, waivers):
    g = b["graph"]
    keep = {k: g.get(k) for k in ("domain", "board", "build", "schema_version", "mode", "components", "pins", "nets", "summary")}
    keep["erc"] = {"findings": [{k: v for k, v in f.items() if k in ("rule", "severity", "detail", "ref", "refs", "net", "wire", "lib_ref", "mpn", "subject_key", "evidence_hash", "status")} for f in (g.get("erc") or {}).get("findings", [])]}
    if g.get("ext", {}).get("panel"):
        keep["ext"] = {"panel": {k: g["ext"]["panel"][k] for k in KEEP_EXT_PANEL}}
    keep["domain"] = keep["domain"] or "pcb"
    return {"build_id": b["build_id"], "build_no": b["build_no"], "schema_version": b.get("schema_version"), "graph": keep,
            "waivers": [{"subject_key": w["subject_key"], "evidence_hash": w["evidence_hash"]} for w in waivers]}

def main(tpl, out, bundles):
    boards = []
    for bd in map(Path, bundles):
        builds = json.loads((bd / "board-graph" / "builds.json").read_text(encoding="utf-8"))
        wp = bd / "board-graph" / "waivers.csv"
        wv = [w for w in csv.DictReader(wp.open(encoding="utf-8")) if not w.get("revoked_at")] if wp.exists() and wp.stat().st_size else []
        last = {}
        for b in builds:
            if b["build_no"] >= last.get(b["graph"]["board"], {"build_no": -1})["build_no"]:
                last[b["graph"]["board"]] = b
        boards += [slim(b, wv) for b in last.values()]
    data = json.dumps(boards, separators=(",", ":"), ensure_ascii=False).replace("</", "<\\/")
    Path(out).write_text(Path(tpl).read_text(encoding="utf-8").replace("__DATA__", data), encoding="utf-8")
    print(out, len(boards), "boards", Path(out).stat().st_size, "bytes")

if __name__ == "__main__":
    main(sys.argv[1], sys.argv[2], sys.argv[3:])
