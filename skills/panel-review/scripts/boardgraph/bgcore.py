"""Board graph core: the small set of helpers every reader and writer of board-graph/builds.json shares.

Standard library only, Python 3.9+. No panel or PCB code: a plugin of your own can copy this file
(or the whole boardgraph/ folder, which adds the viewer) and import it. The format it reads is
docs/board-graph-format.md in the panel-review repo.

    import bgcore
    for bundle in bgcore.find_bundles(folder):
        builds = bgcore.load_builds(bundle)
        for b in bgcore.latest(builds, domain='pcb'):
            g = b['graph']                      # components, pins, nets, erc ...
            f = bgcore.finding('my_rule', 'warning', 'What is wrong, where, what to do.', 'ref=U3', inputs={...}, ref='U3')
        waivers = bgcore.read_waivers(bundle)
        bgcore.apply_waivers(findings, waivers)

Nothing here writes into a bundle.
"""
import csv, hashlib, json
from pathlib import Path

csv.field_size_limit(10**9)

SCHEMAS = ('board-graph/0', 'board-graph/1')   # versions a reader of this core accepts
SCHEMA = 'board-graph/1'                       # what writers write now
SEVERITIES = ('error', 'warning', 'info', 'review')
SKIP_DIRS = {'_panel-review', 'board-graph', 'specs', 'datasheets', 'files', 'where-used', '.git', 'node_modules',
             '_board-viewer', '_bundles'}


# ------------------------------------------------------------------------------------------ reading
def builds_path(bundle):
    return Path(bundle) / 'board-graph' / 'builds.json'


def load_builds(bundle):
    """All builds in <bundle>/board-graph/builds.json (a list), oldest first as stored."""
    return json.loads(builds_path(bundle).read_text(encoding='utf-8'))


def domain(build_or_graph):
    """'pcb', 'panel', ... A build or graph with no graph.domain is a PCB build (board-graph/0)."""
    g = build_or_graph.get('graph', build_or_graph)
    return g.get('domain') or 'pcb'


def latest(builds, domain=None):
    """The latest build of each board (highest build_no per graph.board), in the order boards first appear.
    With domain, only builds of that domain."""
    last = {}
    for b in builds:
        g = b['graph']
        if domain is not None and (g.get('domain') or 'pcb') != domain:
            continue
        if b['build_no'] >= last.get(g['board'], {'build_no': -1})['build_no']:
            last[g['board']] = b
    return list(last.values())


def find_bundles(root, depth=3, skip=SKIP_DIRS):
    """Folders with board-graph/builds.json: root itself, or its subfolders up to `depth` levels down
    (a bundle's own subfolders are not searched)."""
    root = Path(root)
    if builds_path(root).exists():
        yield root
        return
    if depth == 0:
        return
    try:
        kids = sorted(p for p in root.iterdir() if p.is_dir() and p.name not in skip and not p.name.startswith('.'))
    except OSError:
        return
    for k in kids:
        yield from find_bundles(k, depth - 1, skip)


def read_csv(p):
    p = Path(p)
    if not p.exists() or not p.stat().st_size:
        return []
    with p.open(encoding='utf-8-sig', newline='') as fh:
        return list(csv.DictReader(fh))


def read_waivers(bundle):
    """Active waivers (revoked_at empty) from <bundle>/board-graph/waivers.csv."""
    return [w for w in read_csv(Path(bundle) / 'board-graph' / 'waivers.csv') if not w.get('revoked_at')]


def read_findings(bundle):
    """{build_id: board entry of board-graph/findings.json, plus its file's ruleset and created_at}, or {}."""
    p = Path(bundle) / 'board-graph' / 'findings.json'
    if not p.exists():
        return {}
    fd = json.loads(p.read_text(encoding='utf-8'))
    return {x['build_id']: dict(x, ruleset=fd.get('ruleset'), created_at=fd.get('created_at')) for x in fd.get('boards', [])}


# ------------------------------------------------------------------------------------------ findings
def canon_hash(obj, ensure_ascii=False):
    """sha256 of canonical JSON (sorted keys, no spaces). The panel converter hashes with ensure_ascii=True;
    keep each writer's choice, or its evidence hashes (and the waivers that name them) change."""
    return hashlib.sha256(json.dumps(obj, sort_keys=True, separators=(',', ':'), ensure_ascii=ensure_ascii)
                          .encode('utf-8')).hexdigest()


def finding(rule, severity, detail, subject, inputs=None, **fields):
    """A finding in the shared shape. `subject` is what the finding is about, e.g. 'ref=U3', 'net=SDA',
    'pin=2;lib_ref=X': subject_key = '<rule>:<subject>' is what a waiver names, so keep it stable across builds.
    evidence_hash = sha256 of {rule, subject, inputs}: it changes when the evidence changes."""
    if severity not in SEVERITIES:
        raise ValueError(f'severity {severity!r} is not one of {SEVERITIES}')
    f = dict(rule=rule, severity=severity, detail=detail, subject_key=f'{rule}:{subject}', **fields)
    f['evidence_hash'] = canon_hash(dict(rule=rule, subject=f['subject_key'], inputs=inputs or {}))
    return f


def subject_key(f):
    """A finding's subject key, or one made from its ref/net/lib_ref/mpn as older builds keyed them."""
    if f.get('subject_key'):
        return f['subject_key']
    for k in ('ref', 'net', 'lib_ref', 'mpn'):
        if f.get(k):
            return f"{f['rule']}:{k}={f[k]}"
    return None


def waiver_index(waivers):
    return ({w['evidence_hash']: w for w in waivers if w.get('evidence_hash')},
            {w['subject_key']: w for w in waivers if w.get('subject_key')})


def waiver_for(f, index, derive_key=True):
    """The waiver that applies to a finding: same evidence hash, or failing that the same subject key.
    derive_key=False matches only a subject_key the finding carries (no key made from ref/net/...)."""
    by_hash, by_key = index
    return by_hash.get(f.get('evidence_hash')) or by_key.get(subject_key(f) if derive_key else f.get('subject_key'))


def apply_waivers(findings, waivers, derive_key=True):
    """Set waived, waiver_id and status on each finding (in place) and return the list."""
    index = waiver_index(waivers)
    for f in findings:
        w = waiver_for(f, index, derive_key)
        f['waived'] = bool(w)
        f['waiver_id'] = w.get('waiver_id') if w else None
        f['status'] = 'waived' if w else 'open'
    return findings


# ------------------------------------------------------------------------------------------ checking
CORE_COMPONENT = ('id', 'label', 'element_type', 'part_number', 'bom_status', 'dnp', 'unconnected_pins')
CORE_PIN = ('source', 'target', 'pin', 'pin_name', 'electrical', 'polarity')
CORE_NET = ('id', 'label', 'net_class', 'voltage', 'active_low')
NET_CLASSES = {None, 'power', 'ground', 'bus', 'ac_line', 'ac_neutral', 'protective_earth'}


def core_problems(build):
    """Ways a build breaks the core contract in docs/board-graph-format.md; an empty list means it conforms.
    Run it on what your own writer produces."""
    bad = []
    for k in ('build_id', 'build_no', 'schema_version', 'graph', 'created_at'):
        if k not in build:
            bad.append(f'envelope: no {k}')
    g = build.get('graph') or {}
    if build.get('schema_version') not in SCHEMAS:
        bad.append(f"unknown schema_version {build.get('schema_version')}")
    if g.get('build') != build.get('build_no'):
        bad.append('graph.build differs from build_no')
    if g.get('completeness') not in ('complete', 'incomplete'):
        bad.append('graph.completeness')
    comps = {c.get('id') for c in g.get('components', [])}
    nets = {n.get('id') for n in g.get('nets', [])}
    for c in g.get('components', []):
        bad += [f"component {c.get('id')}: no {k}" for k in CORE_COMPONENT if k not in c]
        if c.get('id') != f"C::{c.get('label')}":
            bad.append(f"component id {c.get('id')} is not C::<label>")
    for n in g.get('nets', []):
        bad += [f"net {n.get('id')}: no {k}" for k in CORE_NET if k not in n]
        if not str(n.get('id', '')).startswith('N::'):
            bad.append(f"net id {n.get('id')} is not N::<name>")
        if n.get('net_class') not in NET_CLASSES:
            bad.append(f"net {n.get('id')}: net_class {n.get('net_class')}")
    for p in g.get('pins', []):
        bad += [f"pin {p.get('source')}.{p.get('pin')}: no {k}" for k in CORE_PIN if k not in p]
        if p.get('source') not in comps:
            bad.append(f"pin source {p.get('source')} is not a component")
        if p.get('target') not in nets:
            bad.append(f"pin target {p.get('target')} is not a net")
    for f in (g.get('erc') or {}).get('findings', []):
        if not all(f.get(k) for k in ('rule', 'severity', 'detail', 'evidence_hash')):
            bad.append(f"erc finding {f.get('rule')} lacks the finding shape")
    for k, v in g.items():
        if v == '':
            bad.append(f"graph.{k} is '' (absent values are null)")
    return bad
