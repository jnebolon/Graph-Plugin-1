"""Pilot: write a panel-review graph (panel-graph/0) as board-graph/1 builds.

Core (shared with PCB board graphs): components, pins (component -> net edges),
nets (net_class, voltage), erc.findings (rule, severity, subject_key, evidence_hash).
Everything panel-only goes under graph.ext.panel. Nothing is dropped.

usage: python -I panel_to_board_graph.py <job_folder> <out_builds.json>
Reads <job>/_panel-review/deliver/<panel>_panel_graph.json, design_checks.csv,
load_budget.csv, *_fieldwiring_vs_asbuilt.csv, <job>/files/members.csv, <job>/job.json.
It does not write anything inside _panel-review.
"""
import csv, hashlib, json, os, re, sys, uuid
from collections import Counter, defaultdict
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(os.path.abspath(__file__)).parent))
import bgcore  # noqa: E402

csv.field_size_limit(10**9)
SCHEMA = bgcore.SCHEMA
BUILDER = "panel-to-board-graph/0.1-pilot"
NS = uuid.UUID("6f1d3c3e-2b0c-4b6a-9b55-0c1f2a4d9e10")  # fixed namespace: same input -> same ids
SEV = {"error", "warning", "info", "review"}


def sha256_file(p):
    return hashlib.sha256(Path(p).read_bytes()).hexdigest()


def canon_hash(obj):
    return bgcore.canon_hash(obj, ensure_ascii=True)   # this writer's hashes have always been ASCII-escaped


def read_csv(p):
    p = Path(p)
    return list(csv.DictReader(p.open(encoding="utf-8-sig"))) if p.exists() else []


def split_pin(ref, devices):
    """'B-01[RUN]:p2' -> ('B-01', 'RUN/p2'); 'PLC1:SA:3' -> ('PLC1', 'SA/3')."""
    dev, _, pin = ref.rpartition(":")
    if dev in devices:
        return dev, pin, None
    m = re.match(r"^(.*?)\[(.+)\]$", dev)
    if m and m.group(1) in devices:
        return m.group(1), f"{m.group(2)}/{pin}", dev
    if ":" in dev:
        base, _, sub = dev.partition(":")
        if base in devices:
            return base, f"{sub}/{pin}", dev
    return dev, pin, dev  # not in the device list: becomes an 'unlisted' component


# --------------------------------------------------------------------------- nets
def classify_nets(g, pin_edges):
    """net_class / voltage from power-supply, incoming-feed and ground pins, then
    carried through 2-pin circuit breakers and the disconnect's pole pairs."""
    cat = {t: d["category"] for t, d in g["devices"].items()}
    by_net = defaultdict(list)
    for e in pin_edges:
        by_net[e["net"]].append((e["dev"], e.get("pin_name", e["pin"])))
    cls = {}

    def setc(n, c, v, src):
        if n not in cls:
            cls[n] = (c, v, src)

    for n, members in by_net.items():
        for dev, pin in members:
            c = cat.get(dev)
            if c == "power_supply" and pin == "-":
                setc(n, "ground", 0.0, f"rule:dc_common({dev}:-)")
            elif c == "power_supply" and pin == "+":
                setc(n, "power", 24.0, f"rule:psu_output({dev}:+)")
        for dev, pin in members:
            c = cat.get(dev)
            if (c == "power_supply" and pin == "L/+") or (dev == "SUPPLY" and pin.endswith("L1")):
                setc(n, "ac_line", 120.0, f"rule:ac_feed({dev}:{pin})")
            elif (c == "power_supply" and pin == "N/-") or (dev == "SUPPLY" and pin.endswith("/N")):
                setc(n, "ac_neutral", 0.0, f"rule:ac_feed({dev}:{pin})")
        for dev, pin in members:
            if pin in ("G", "GND", "PE") or pin.endswith("GND") or pin.endswith("/G"):
                setc(n, "protective_earth", 0.0, f"rule:earth_pin({dev}:{pin})")
    # carry through pass-through parts
    dev_pin_net = defaultdict(dict)
    for e in pin_edges:
        dev_pin_net[e["dev"]].setdefault(e.get("pin_name", e["pin"]), e["net"])
    pairs = []
    for t, d in g["devices"].items():
        if d["category"] in ("circuit_breaker", "fuse") and len(d["pins"]) == 2:
            pairs.append((t, d["pins"][0], d["pins"][1]))
        if d["category"] == "disconnect":
            ps = d["pins"]
            pairs += [(t, ps[i], ps[i + 1]) for i in range(0, len(ps) - 1, 2)]
    changed = True
    while changed:
        changed = False
        for t, a, b in pairs:
            na, nb = dev_pin_net[t].get(a), dev_pin_net[t].get(b)
            if not na or not nb:
                continue
            for x, y in ((na, nb), (nb, na)):
                if x in cls and y not in cls and cls[x][0] in ("power", "ac_line", "ac_neutral"):
                    cls[y] = (cls[x][0], cls[x][1], f"propagated:{t}")
                    changed = True
    return cls


# --------------------------------------------------------------------------- findings
def findings_for(panel, checks, devices):
    out = []
    for r in checks:
        if r["panel"] not in (panel, "all", "compare"):
            continue
        sev = r["severity"] if r["severity"] in SEV else "info"
        f = {"rule": r["check"], "severity": sev, "detail": r["finding"],
             "category": r["category"] or None, "basis": r["basis"] or None,
             "status": r["status"] or None, "panel_scope": r["panel"]}
        key = None
        if r["device"]:
            refs = [x.strip() for x in r["device"].split("/") if x.strip()]
            f["ref"] = refs[0] if len(refs) == 1 else None
            f["refs"] = refs
            key = "ref=" + ",".join(refs)
        if r["net"]:
            f["net"] = r["net"]
            key = key or f"net={r['net']}"
        if r["wire"]:
            f["wire"] = r["wire"]
            key = key or f"wire={r['wire']}"
        if not key:
            key = "detail=" + canon_hash(r["finding"])[:12]
        f["subject_key"] = f"{r['check']}:{key}"
        f["evidence_hash"] = canon_hash({"rule": r["check"], "subject": f["subject_key"], "detail": r["finding"]})
        out.append({k: v for k, v in f.items() if v is not None})
    return out


# --------------------------------------------------------------------------- build
def build_panel(job, panel, pcfg, created_at):
    deliver = job / "_panel-review" / "deliver"
    gpath = deliver / f"{panel}_panel_graph.json"
    g = json.loads(gpath.read_text(encoding="utf-8"))
    devices = g["devices"]

    pin_edges, unlisted = [], {}
    for n in g["nets"]:
        for ref in n["pins"]:
            dev, pin, raw = split_pin(ref, devices)
            if dev not in devices:
                unlisted.setdefault(dev, set()).add(pin)
            pin_edges.append({"dev": dev, "pin": pin, "raw": ref, "net": n["id"]})
    # One label drawn on several physical terminals of a part (a supply's three '-' outputs, which
    # the panel graph keeps apart as duplicate_pin_label) would otherwise put one pin on several
    # nets. Number them '-#1', '-#2'; pin_name keeps the drawn label.
    pin_nets = defaultdict(list)
    for e in pin_edges:
        if e["net"] not in pin_nets[(e["dev"], e["pin"])]:
            pin_nets[(e["dev"], e["pin"])].append(e["net"])
    for e in pin_edges:
        e["pin_name"] = e["pin"]
        ns = pin_nets[(e["dev"], e["pin"])]
        if len(ns) > 1:
            e["pin"] = f"{e['pin']}#{ns.index(e['net']) + 1}"
    net_cls = classify_nets(g, pin_edges)

    used = defaultdict(set)
    for e in pin_edges:
        used[e["dev"]] |= {e["pin_name"], e["pin_name"].rsplit("/", 1)[-1]}   # 'FAULT/p2' uses device pin p2

    components = []
    for t, d in devices.items():
        bom = d["bom"][0] if d["bom"] else {}
        ds = d["datasheets"][0] if d["datasheets"] else None
        components.append({
            "id": f"C::{t}", "label": t, "element_type": d["category"],
            "part_number": (d["pn"] or [None])[0],
            "manufacturer": bom.get("supplier") or None,
            "description": bom.get("description") or None,
            "bom_line": int(bom["pos"]) if bom.get("pos", "").isdigit() else None,
            "bom_status": "present" if d["in_bom"] else "absent",
            "dnp": False, "dnp_source": None,
            "sheet": str(d["sheets"][0]) if d["sheets"] else None,
            "datasheet": ds["doc_number"] if ds else None,
            "unconnected_pins": sorted(set(d["pins"]) - used[t]),
        })
    for t, pins in sorted(unlisted.items()):
        components.append({
            "id": f"C::{t}", "label": t, "element_type": "unlisted", "part_number": None,
            "manufacturer": None, "description": None, "bom_line": None, "bom_status": "absent",
            "dnp": False, "dnp_source": None, "sheet": None, "datasheet": None, "unconnected_pins": [],
        })

    pins = [{
        "source": f"C::{e['dev']}", "target": f"N::{e['net']}", "pin": e["pin"], "pin_name": e["pin_name"],
        "electrical": None, "electrical_source": None, "polarity": None, "polarity_source": None,
        "function": None, "function_source": None, "drawn_as": e["raw"],
    } for e in pin_edges]

    nets = []
    for n in g["nets"]:
        c, v, src = net_cls.get(n["id"], (None, None, None))
        nets.append({"id": f"N::{n['id']}", "label": n["name"], "net_class": c,
                     "net_class_source": src, "voltage": v,
                     "voltage_source": src if v is not None else None, "active_low": False})

    findings = findings_for(panel, read_csv(deliver / "design_checks.csv"), devices)
    by_sev = Counter(f["severity"] for f in findings)

    members = [{"name": r["filename"], "role": r["role"], "doc_number": r["doc_number"],
                "sha256": r["sha256"]} for r in read_csv(job / "files" / "members.csv")]
    src_sha = sha256_file(gpath)
    build_id = str(uuid.uuid5(NS, f"{job.name}/{panel}/{src_sha}"))

    ext_panel = {
        "source_graph": {"file": f"_panel-review/deliver/{gpath.name}", "schema": g.get("schema"), "sha256": src_sha},
        "sheets": g["sheets"],
        "devices": {t: {k: d.get(k) for k in ("pins", "functions", "sheets", "bom", "pn", "pin_aliases",
                                              "datasheets", "equipment_bom", "models", "on_pid", "pid_sheets")
                        if k in d} for t, d in devices.items()},
        "wires": g["wires"], "jumpers": g["jumpers"], "cables": g["cables"],
        "net_signals": {n["id"]: {"signals": n["signals"], "wires": n["wires"], "sheets": n["sheets"]} for n in g["nets"]},
        "checks": g["checks"], "tag_reconciliation": g["tag_reconciliation"],
        "inferred_devices": g["inferred_devices"], "bom_designations_not_drawn": g["bom_designations_not_drawn"],
        "datasheet_coverage": g["datasheet_coverage"], "issues": g["issues"],
        "load_budget": [r for r in read_csv(deliver / "load_budget.csv") if r["panel"] == panel],
        "fieldwiring_vs_asbuilt": read_csv(deliver / f"{panel}_fieldwiring_vs_asbuilt.csv"),
        "panel_config": pcfg,
    }
    covered = [x for x in g["datasheet_coverage"] if x["covered"]]
    graph = {
        "domain": "panel", "mode": "panel", "board": f"{job.name}/{panel}", "build": 1,
        "schema_version": SCHEMA, "completeness": "complete",
        "components": components, "pins": pins, "nets": nets,
        "erc": {"count": len(findings), "findings": findings,
                "by_severity": {s: by_sev.get(s, 0) for s in ("error", "warning", "info", "review")}},
        "summary": {
            "components": len(components), "nets": len(nets), "pin_instances": len(pins),
            "net_class_counts": dict(Counter(n["net_class"] or "signal_or_unclassified" for n in nets)),
            "component_mix": dict(Counter(c["element_type"] for c in components)),
            "bom_lines_matched": sum(1 for c in components if c["bom_status"] == "present"),
            "components_with_datasheet": sum(1 for c in components if c["datasheet"]),
            "wires": len(g["wires"]),
        },
        "datasheet_coverage": {"scope": "panel", "required": len(g["datasheet_coverage"]),
                               "found_required": len(covered),
                               "missing": [x["device"] for x in g["datasheet_coverage"] if not x["covered"]],
                               "complete": len(covered) == len(g["datasheet_coverage"])},
        "provenance": {"schema": "provenance/1", "members": members,
                       "declared": {"from": "job.json", "text": pcfg.get("schematic"), "revision": g["source"].get("revision")}},
        "conventions": {
            "schema": "board-graph/1 pilot: shared core (components, pins, nets, erc) + ext.<domain>.",
            "absent values": "null, never ''.",
            "net.net_class": "power|ground|bus|ac_line|ac_neutral|protective_earth|null; see net_class_source.",
            "pin.pin": "panel sub-elements are written ELEMENT/pin, e.g. B-01[RUN]:p2 -> C::B-01 pin RUN/p2; drawn_as keeps the original. A label drawn on several terminals of one part (e.g. a supply's three '-') becomes -#1, -#2; pin_name keeps the label.",
            "component.element_type": "panel category; 'unlisted' = appears on a net but not in the panel device list.",
            "erc.findings": "from design_checks.csv; evidence_hash = sha256 of canonical {rule, subject, detail}.",
        },
        "ext": {"panel": ext_panel},
    }
    return {
        "build_id": build_id, "build_no": 1, "schema_version": SCHEMA, "mode": "panel", "incomplete": False,
        "graph": graph,
        "summary": {"components": len(components), "nets": len(nets), "pin_instances": len(pins),
                    "erc": graph["erc"]["by_severity"], "completeness": "complete"},
        "sources": {"board": graph["board"], "members": members, "bundle_id": None,
                    "versions": {"builder": BUILDER}},
        "created_at": created_at,
    }


def main(job, out):
    job = Path(job)
    cfg = json.loads((job / "job.json").read_text(encoding="utf-8"))
    created = datetime.now(timezone.utc).isoformat()
    builds = [build_panel(job, p, cfg["panels"][p], created) for p in cfg["panels"]]
    Path(out).write_text(json.dumps(builds, indent=1, ensure_ascii=False), encoding="utf-8")
    for b in builds:
        s = b["graph"]["summary"]
        print(b["graph"]["board"], b["build_id"], s["components"], "components", s["nets"], "nets",
              s["pin_instances"], "pins", s["net_class_counts"])


if __name__ == "__main__":
    main(sys.argv[1], sys.argv[2])
