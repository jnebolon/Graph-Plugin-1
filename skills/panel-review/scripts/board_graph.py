"""Write the job's board graph and refresh the board graph viewer (last step of the outputs stage).

  python board_graph.py [--job <folder>]

1. Writes <job>/board-graph/builds.json from the panel review outputs (_panel-review/deliver/),
   using boardgraph/panel_to_board_graph.py, so the shared board-graph format is current after
   every review. A builds.json that holds any non-panel build (a PCB bundle) is never written;
   the step says so and the stage carries on.
2. Rebuilds board_graph_viewer.html. When the job's parent folder holds other bundles (folders
   with board-graph/builds.json, for example a folder of PCB bundles), the viewer is written to
   <parent>/board_graph_viewer.html with every bundle found there; otherwise to
   <job>/board_graph_viewer.html with this job only. Other bundles are only read.

Standard library only. Does not write inside _panel-review/.
"""
import io, os, sys, contextlib
from pathlib import Path

import cfg

HERE = Path(os.path.abspath(__file__)).parent
sys.path.insert(0, str(HERE / 'boardgraph'))
import board_viewer, panel_to_board_graph  # noqa: E402

cfg.skip_without_panels('board_graph.py')
job = Path(cfg.JOB)
bp = job / 'board-graph' / 'builds.json'


def bundle(d):
    p = d / 'board-graph' / 'builds.json'
    return p if p.is_file() else None


# 1. builds.json for this job
if bp.exists() and board_viewer.domains(bp) != {'panel'}:
    print(f'board_graph.py: {bp} holds {sorted(board_viewer.domains(bp))} builds, not written')
else:
    bp.parent.mkdir(exist_ok=True)
    # Written in place (the builds are assembled first), like every other output: no temp file to
    # delete afterwards, so it works on folders where deleting needs permission.
    with contextlib.redirect_stdout(io.StringIO()) as log:
        panel_to_board_graph.main(str(job), str(bp))
    print(log.getvalue().rstrip())
    print(f'wrote {bp}')

# 2. viewer: next to sibling bundles when there are any, else in the job folder
parent = job.parent
siblings = [d for d in board_viewer.walk(parent) if d.resolve() != job.resolve()
            and job.resolve() not in d.resolve().parents and bundle(d)
            and board_viewer.domains(bundle(d)) != {'unreadable'}]
root = parent if siblings and bundle(job) else job
out = root / 'board_graph_viewer.html'
buf = io.StringIO()
with contextlib.redirect_stdout(buf):
    board_viewer.main([str(root), '--no-convert', '--out', str(out)])
skipped = [l for l in buf.getvalue().splitlines() if l.startswith('skip bundle')]
for l in skipped:
    print(l)
print(f'viewer {out} ({len(siblings) if root == parent else 0} other bundles)')
