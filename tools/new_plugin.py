"""Start a new plugin of your own, built on board graphs, from templates/plugin-starter.

    python tools/new_plugin.py <new folder> --name <plugin-name> [--title "..."] [--description "..."]
                               [--author "..."] [--with-viewer]

Writes a ready-to-run plugin into <new folder> (which must not exist yet): plugin manifest, one skill with
an example check (IC power pins without a decoupling capacitor), the board-graph helpers (bgcore.py, copied
from this repo), a made-up sample board, tests, a packaging script and a CI workflow. --with-viewer also
copies the board graph viewer. Nothing in this repo changes.

Then:  cd <new folder>;  python -m unittest discover -s tests -t tests;  git init;  and push it to a repo
of its own. See CONTRIBUTING.md section 10.
"""
import argparse, json, re, shutil, sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
TEMPLATE = ROOT / 'templates' / 'plugin-starter'
BOARDGRAPH = ROOT / 'skills' / 'panel-review' / 'scripts' / 'boardgraph'
SAMPLE = ROOT / 'tests' / 'sample' / 'sample-pcb'
CORE = ['bgcore.py']
VIEWER = ['board_viewer.py', 'make_viewer.py', 'board_viewer_template.html', 'panel_to_board_graph.py', 'shared_analyses.py']
TEXT = {'.py', '.md', '.json', '.yml', '.txt', '.html', '.csv', ''}


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split('\n\n')[0])
    ap.add_argument('dest')
    ap.add_argument('--name', required=True, help='lowercase letters, digits and hyphens, e.g. emc-checks')
    ap.add_argument('--title', help='human name, e.g. "EMC checks" (default: from --name)')
    ap.add_argument('--description', default='Design checks on board graphs.')
    ap.add_argument('--author', default='')
    ap.add_argument('--with-viewer', action='store_true', help='also copy the board graph viewer scripts')
    a = ap.parse_args(argv)

    if not re.fullmatch(r'[a-z][a-z0-9-]{1,40}', a.name) or a.name == 'panel-review':
        sys.exit(f'--name {a.name!r}: use lowercase letters, digits and hyphens (2-41 characters), not panel-review')
    dest = Path(a.dest).resolve()
    if dest.exists():
        sys.exit(f'{dest} already exists; pick a new folder')
    title = a.title or a.name.replace('-', ' ').capitalize()
    version = json.loads((ROOT / '.claude-plugin' / 'plugin.json').read_text(encoding='utf-8'))['version']
    subs = {'__plugin__': a.name, '__title__': title, '__description__': a.description.rstrip('.') + '.',
            '__author__': a.author}

    for src in sorted(TEMPLATE.rglob('*')):
        if '__pycache__' in src.parts:
            continue
        rel = src.relative_to(TEMPLATE).as_posix().replace('__plugin__', a.name)
        out = dest / rel
        if src.is_dir():
            out.mkdir(parents=True, exist_ok=True)
            continue
        out.parent.mkdir(parents=True, exist_ok=True)
        if src.suffix in TEXT:
            t = src.read_text(encoding='utf-8')
            for k, v in subs.items():
                t = t.replace(k, v)
            out.write_bytes(t.encode('utf-8'))   # LF as in the template (write_text has no newline= before 3.10)
        else:
            shutil.copy2(src, out)

    bg = dest / 'skills' / a.name / 'scripts' / 'boardgraph'
    bg.mkdir(parents=True, exist_ok=True)
    for f in CORE + (VIEWER if a.with_viewer else []):
        shutil.copy2(BOARDGRAPH / f, bg / f)
    (bg / 'SOURCE.txt').write_bytes((
        f'Copied from the panel-review plugin {version}: skills/panel-review/scripts/boardgraph/.\n'
        'To update, copy the newer files from there and run the tests. Change them there, not here.\n'
    ).encode('utf-8'))
    shutil.copytree(SAMPLE, dest / 'tests' / 'sample' / SAMPLE.name)

    print(f'{a.name}: written to {dest}')
    print('next: cd there, run  python -m unittest discover -s tests -t tests , then git init and push to a new repo')


if __name__ == '__main__':
    main()
