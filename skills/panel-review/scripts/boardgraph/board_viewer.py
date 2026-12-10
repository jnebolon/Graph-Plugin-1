"""Build the board graph viewer (one self-contained HTML file) for every bundle found.

usage: python -I board_viewer.py <folder> [<folder> ...] [--out <file.html>] [--no-convert] [--list] [--datasheet-url <template>]

A bundle is any folder (up to 3 levels below each <folder>) with board-graph/builds.json.
A panel job is a folder with job.json and _panel-review/deliver/*_panel_graph.json. For each
panel job, board-graph/builds.json is (re)written from the panel review when it is missing or
older than the panel review outputs, unless --no-convert is given. A builds.json that holds
any non-panel build (a PCB bundle) is never written.

The viewer is written to --out, default <first folder>/board_graph_viewer.html.
--list only prints what was found and what would be converted.
--datasheet-url links each part's datasheet to the document library: a URL with {doc} where the
document number goes (job.json "datasheet_url" does the same for one bundle).
"""
import json, os, sys
from pathlib import Path

HERE = Path(os.path.abspath(__file__)).parent
sys.path.insert(0, str(HERE))
import make_viewer, panel_to_board_graph  # noqa: E402

SKIP = {"_panel-review", "board-graph", "specs", "datasheets", "files", ".git", "node_modules"}


def walk(root, depth=3):
    root = Path(root)
    yield root
    if depth == 0:
        return
    try:
        kids = sorted(p for p in root.iterdir() if p.is_dir() and p.name not in SKIP and not p.name.startswith("."))
    except OSError:
        return
    for k in kids:
        yield from walk(k, depth - 1)


def panel_sources(d):
    deliver = d / "_panel-review" / "deliver"
    if not (d / "job.json").exists() or not deliver.is_dir():
        return []
    graphs = list(deliver.glob("*_panel_graph.json"))
    if not graphs:
        return []
    return graphs + [p for p in (deliver / "design_checks.csv", deliver / "load_budget.csv", d / "job.json") if p.exists()] \
        + list(deliver.glob("*_fieldwiring_vs_asbuilt.csv"))


def pcb_sources(d):
    """A PCB bundle not yet built: .SchDoc sheets in <d>/files/ (or <d>), no builds.json.
    The viewer does not build it; pcb_graph.py (pcb-graph skill) does. A folder split into _bundles/ is not one."""
    root = d / "files" if (d / "files").is_dir() else d
    try:
        names = [p.suffix.lower() for p in root.iterdir() if p.is_file()]
    except OSError:
        return False
    # a mixed folder split by intake.py --split: its bundles are in _bundles/, the folder itself is not one
    return ".schdoc" in names and not (d / "board-graph" / "builds.json").exists() and not (d / "_bundles").is_dir()


def domains(builds_path):
    try:
        return {(b.get("graph") or {}).get("domain") or "pcb" for b in json.loads(builds_path.read_text(encoding="utf-8"))}
    except Exception:
        return {"unreadable"}


def main(argv):
    out, convert, list_only, roots, ds_url = None, True, False, [], None
    it = iter(argv)
    for a in it:
        if a == "--out":
            out = next(it)
        elif a == "--datasheet-url":
            ds_url = next(it)
        elif a == "--no-convert":
            convert = False
        elif a == "--list":
            list_only = True
        else:
            roots.append(a)
    if not roots:
        sys.exit(__doc__)
    seen, bundles, actions = set(), [], []
    for r in roots:
        for d in walk(r):
            key = d.resolve()
            if key in seen:
                continue
            seen.add(key)
            bp = d / "board-graph" / "builds.json"
            src = panel_sources(d)
            if src:
                if bp.exists() and domains(bp) != {"panel"}:
                    actions.append(f"skip convert {d}: builds.json holds non-panel builds {sorted(domains(bp))}")
                elif convert and (not bp.exists() or bp.stat().st_mtime < max(p.stat().st_mtime for p in src)):
                    actions.append(f"convert {d} -> {bp}")
                    if not list_only:
                        bp.parent.mkdir(exist_ok=True)
                        panel_to_board_graph.main(str(d), str(bp))
            if not src and pcb_sources(d):
                actions.append(f"pcb bundle without a board graph {d}: build it with pcb_graph.py (pcb-graph skill)")
            if bp.exists() and domains(bp) == {"unreadable"}:
                actions.append(f"skip bundle {d}: board-graph/builds.json will not load")
            elif bp.exists() or (src and list_only and convert):
                bundles.append(d)
    for a in actions:
        print(a)
    for b in bundles:
        print("bundle", b, sorted(domains(b / "board-graph" / "builds.json")) if (b / "board-graph" / "builds.json").exists() else "(to convert)")
    if list_only:
        return
    if not bundles:
        sys.exit("no bundle with board-graph/builds.json found")
    out = out or str(Path(roots[0]) / "board_graph_viewer.html")
    make_viewer.main(str(HERE / "board_viewer_template.html"), out, [str(b) for b in bundles], ds_url)


if __name__ == "__main__":
    main(sys.argv[1:])
