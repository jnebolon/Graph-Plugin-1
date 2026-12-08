"""Shared analyses that read ONLY the board-graph core, so they run the same on
PCB builds (board-graph/0) and panel builds (board-graph/1, domain=panel).

Core read: graph.components[id,label,element_type,part_number,unconnected_pins],
graph.pins[source,target,pin], graph.nets[id,label,net_class,voltage],
graph.erc.findings[rule,severity,evidence_hash,subject_key?,ref?,net?,lib_ref?,mpn?].
Never reads graph.ext.

usage: python -I shared_analyses.py <bundle_dir> [<bundle_dir> ...] > report.md
Each bundle_dir needs board-graph/builds.json; board-graph/waivers.csv is optional.
The last build of each board in builds.json is analysed.
"""
import csv, json, sys
from collections import Counter, defaultdict
from pathlib import Path

csv.field_size_limit(10**9)


def load(bundle):
    bundle = Path(bundle)
    builds = json.loads((bundle / "board-graph" / "builds.json").read_text(encoding="utf-8"))
    last = {}
    for b in builds:
        g = b["graph"]
        if b["build_no"] >= last.get(g["board"], {"build_no": -1})["build_no"]:
            last[g["board"]] = b
    wp = bundle / "board-graph" / "waivers.csv"
    waivers = [w for w in csv.DictReader(wp.open(encoding="utf-8"))] if wp.exists() and wp.stat().st_size else []
    waivers = [w for w in waivers if not w.get("revoked_at")]
    return [(b["graph"], waivers) for b in last.values()]


def subject_key(f):
    if f.get("subject_key"):
        return f["subject_key"]
    for k in ("ref", "net", "lib_ref", "mpn"):
        if f.get(k):
            return f"{f['rule']}:{k}={f[k]}"
    return None


# 1 ---------------------------------------------------------------- inventory
def inventory(g):
    return {
        "domain": g.get("domain", "pcb"),
        "components": len(g["components"]), "nets": len(g["nets"]), "pin_edges": len(g["pins"]),
        "net_classes": dict(Counter(n["net_class"] or "unclassified" for n in g["nets"]).most_common()),
        "rails": dict(Counter(f"{n['net_class']} {n['voltage']:g} V" for n in g["nets"]
                              if n["voltage"] is not None).most_common()),
        "top_types": Counter(c["element_type"] for c in g["components"]).most_common(5),
    }


# 2 ---------------------------------------------------------------- net membership
def membership(g):
    net_members = defaultdict(list)
    comp_nets = defaultdict(set)
    for p in g["pins"]:
        ref = p["source"].split("::", 1)[1]
        net_members[p["target"]].append(f"{ref}.{p['pin']}")
        comp_nets[ref].add(p["target"])
    label = {n["id"]: n["label"] for n in g["nets"]}
    biggest = sorted(net_members, key=lambda n: -len(net_members[n]))[:3]
    # neighbours of the most-connected component: what it is wired to
    hub = max(comp_nets, key=lambda r: len(comp_nets[r]))
    neighbours = set()
    for n in comp_nets[hub]:
        neighbours |= {m.rsplit(".", 1)[0] for m in net_members[n]}
    neighbours.discard(hub)
    return {"biggest_nets": [(label[n], len(net_members[n])) for n in biggest],
            "hub": hub, "hub_nets": len(comp_nets[hub]), "hub_neighbours": len(neighbours)}


# 3 ---------------------------------------------------------------- where-used
def where_used(boards):
    wu = defaultdict(lambda: defaultdict(list))
    for board, g in boards:
        for c in g["components"]:
            if c.get("part_number"):
                wu[c["part_number"]][board].append(c["label"])
    return wu


# 4 ---------------------------------------------------------------- findings + waivers
def findings(g, waivers):
    by_hash = {w["evidence_hash"]: w for w in waivers}
    by_key = {w["subject_key"]: w for w in waivers}
    fs = g["erc"]["findings"]
    waived_hash = sum(1 for f in fs if f.get("evidence_hash") in by_hash)
    waived_key = sum(1 for f in fs if f.get("evidence_hash") not in by_hash and subject_key(f) in by_key)
    keyed = sum(1 for f in fs if subject_key(f))
    return {"findings": len(fs), "by_severity": dict(Counter(f["severity"] for f in fs)),
            "top_rules": Counter(f["rule"] for f in fs).most_common(4),
            "with_subject_key": keyed, "waivers": len(waivers),
            "waived_by_evidence_hash": waived_hash, "waived_by_subject_key_only": waived_key}


# 5 ---------------------------------------------------------------- connectivity checks
def connectivity(g):
    pin_nets = defaultdict(set)
    net_pins = defaultdict(set)
    comp_nets = defaultdict(set)
    for p in g["pins"]:
        ref = p["source"].split("::", 1)[1]
        pin_nets[(ref, p["pin"])].add(p["target"])
        net_pins[p["target"]].add((ref, p["pin"]))
        comp_nets[ref].add(p["target"])
    multi = sorted(f"{r}.{pn}" for (r, pn), ns in pin_nets.items() if len(ns) > 1)
    single = sorted(n for n, ps in net_pins.items() if len(ps) == 1)
    pins_per = Counter(p["source"].split("::", 1)[1] for p in g["pins"])
    one_net = sorted(r for r, ns in comp_nets.items() if len(ns) == 1 and pins_per[r] > 1)
    unconnected = sum(len(c.get("unconnected_pins") or []) for c in g["components"])
    return {"pins_on_several_nets": multi, "single_pin_nets": single,
            "components_all_pins_one_net": one_net, "unconnected_pins": unconnected}


def main(bundles):
    boards = []
    for b in bundles:
        for g, w in load(b):
            boards.append((g["board"], g, w))
    print("# Shared analyses on the board-graph core\n")
    for board, g, w in boards:
        inv, mem, fnd, con = inventory(g), membership(g), findings(g, w), connectivity(g)
        print(f"## {board}  (domain: {inv['domain']}, build {g.get('build')}, schema {g.get('schema_version')})\n")
        print(f"1. **Inventory**: {inv['components']} components, {inv['nets']} nets, {inv['pin_edges']} pin edges. "
              f"Net classes {inv['net_classes']}. Nets with a voltage {inv['rails']}. Most common types {inv['top_types']}.")
        print(f"2. **Net membership**: biggest nets {mem['biggest_nets']}. Most-connected component "
              f"{mem['hub']} is on {mem['hub_nets']} nets and wired to {mem['hub_neighbours']} other components.")
        print(f"3. **Findings + waivers**: {fnd['findings']} findings {fnd['by_severity']}; top rules {fnd['top_rules']}; "
              f"{fnd['with_subject_key']} have a subject key; {fnd['waivers']} active waivers, "
              f"{fnd['waived_by_evidence_hash']} findings waived by evidence hash, "
              f"{fnd['waived_by_subject_key_only']} by subject key only.")
        print(f"4. **Connectivity checks**: {len(con['pins_on_several_nets'])} pins on more than one net "
              f"{con['pins_on_several_nets'][:6]}; {len(con['single_pin_nets'])} single-pin nets; "
              f"{len(con['components_all_pins_one_net'])} multi-pin components with every pin on one net "
              f"{con['components_all_pins_one_net'][:6]}; {con['unconnected_pins']} unconnected pins.\n")
    wu = where_used([(b, g) for b, g, _ in boards])
    shared = {pn: d for pn, d in wu.items() if len(d) > 1}
    print("## 5. Where-used across all boards\n")
    print(f"{len(wu)} distinct part numbers; {len(shared)} used on more than one board.\n")
    for pn, d in sorted(shared.items(), key=lambda x: -sum(len(v) for v in x[1].values()))[:12]:
        print(f"- `{pn}`: " + "; ".join(f"{b} ({len(r)}: {', '.join(sorted(r)[:5])}{'…' if len(r) > 5 else ''})" for b, r in d.items()))


if __name__ == "__main__":
    main(sys.argv[1:])
