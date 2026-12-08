"""Run the panel-review pipeline for a job folder.

  python run_all.py [--job <folder>] [graph|checks|outputs|all]

  graph    graph_build -> altium (boards) -> enrich -> validate (field wiring) -> markups (stage: /panel-graph)
  checks   checks -> dschecks -> review -> deep (+ compare) -> collect   (stage: /panel-checks; panels only)
  outputs  export CSVs -> viewer HTML -> build/test pack xlsx -> board-graph/builds.json + board graph viewer
                                                                       (stage: /panel-report; panels only)
  all      everything, in order (default)

Needs Python 3.9+, pymupdf and openpyxl. Every script reads job.json and parts.json from the job
folder (PANEL_JOB or --job) and writes to <job>/_panel-review/work and /deliver.
"""
import os, sys, subprocess, json, time

# A cp1252 console (Windows-native Python) must not crash on the non-ASCII symbols in check messages.
if hasattr(sys.stdout, 'reconfigure'):
    sys.stdout.reconfigure(errors='replace'); sys.stderr.reconfigure(errors='replace')

HERE = os.path.dirname(os.path.abspath(__file__))
args = sys.argv[1:]
job = None
if '--job' in args:
    i = args.index('--job'); job = args[i + 1]; del args[i:i + 2]
env = dict(os.environ, PYTHONUTF8='1', PYTHONIOENCODING='utf-8')   # children write UTF-8 on every OS
if job: env['PANEL_JOB'] = os.path.abspath(job)
stage = args[0] if args else 'all'
STAGES = {
    'graph': ['graph_build.py', 'altium.py', 'enrich.py', 'validate.py', 'markups.py'],
    'checks': ['checks.py', 'dschecks.py', 'review.py', 'deep.py', 'collect.py'],
    'outputs': ['export.py', 'viewer.py', 'build_pack.py', 'board_graph.py'],
}
order = STAGES[stage] if stage in STAGES else STAGES['graph'] + STAGES['checks'] + STAGES['outputs']
for s in order:
    t = time.time()
    r = subprocess.run([sys.executable, os.path.join(HERE, s)], env=env, capture_output=True, text=True,
                       encoding='utf-8', errors='replace')
    tail = (r.stdout.strip().splitlines() or [''])[-1][:200]
    print(f'{s:16s} {"ok " if r.returncode == 0 else "FAILED"} {time.time() - t:5.1f}s  {tail}')
    if r.returncode != 0:
        print(r.stderr[-3000:]); sys.exit(r.returncode)
