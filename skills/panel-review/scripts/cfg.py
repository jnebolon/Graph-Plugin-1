"""Job configuration shared by every panel-review script.

The job folder holds job.json (drawings, panels, role tags) and parts.json (datasheet facts per
part number). Scripts find it through the PANEL_JOB environment variable, or a --job argument,
or the current directory. All work files go to <job>/<work_dir> (default _panel-review/work),
deliverables to <job>/<deliver_dir> (default _panel-review/deliver).
"""
import json, os, re, sys

def _job_dir():
    for i, a in enumerate(sys.argv):
        if a == '--job' and i + 1 < len(sys.argv):
            d = sys.argv[i + 1]; del sys.argv[i:i + 2]; return os.path.abspath(d)
    return os.path.abspath(os.environ.get('PANEL_JOB', '.'))

JOB = _job_dir()
_jf = os.path.join(JOB, 'job.json')
if not os.path.exists(_jf):
    sys.exit(f'job.json not found in {JOB}. Set PANEL_JOB or pass --job <folder>.')
J = json.load(open(_jf, encoding='utf-8'))
_pf = os.path.join(JOB, J.get('parts_file', 'parts.json'))
PARTS_DOC = json.load(open(_pf, encoding='utf-8')) if os.path.exists(_pf) else {'parts': {}, 'patterns': []}
PARTS = PARTS_DOC.get('parts', {})
PATTERNS = PARTS_DOC.get('patterns', [])

OUT = os.path.join(JOB, J.get('work_dir', '_panel-review/work'))
DELIVER = os.path.join(JOB, J.get('deliver_dir', '_panel-review/deliver'))
os.makedirs(OUT, exist_ok=True); os.makedirs(DELIVER, exist_ok=True)

PANELS = list(J.get('panels', {}))       # panel checks iterate PANELS only, so they never see boards
BOARDS = list(J.get('boards', {}))       # PCB assemblies read from Altium .SchDoc files (altium.py): graph only
if set(PANELS) & set(BOARDS):            # both would write <name>_graph.json
    sys.exit(f'job.json: {sorted(set(PANELS) & set(BOARDS))} named as both a panel and a board; use distinct names.')
NETS = J.get('nets', {})
PE_BARS = set(NETS.get('pe_bars', []))
DC_COMMONS = set(NETS.get('dc_commons', []))
AC_NEUTRAL = set(NETS.get('ac_neutral_bars', []))
SUPPLY = NETS.get('supply_tag', 'SUPPLY')
DISCONNECT = NETS.get('disconnect', 'DIS1')
DIS_LOAD_PINS = NETS.get('disconnect_load_pins', ['2', '6', '8'])
DIS_LINE_PINS = NETS.get('disconnect_line_pins', ['1', '3', '5', '7'])
MAIN_BREAKER = NETS.get('main_breaker')
COLOURS = J.get('colours', {'PE': ['Green-Yellow'], 'AC neutral': ['White'], 'AC line': ['Black'],
                            'DC 0V': ['WhiteBlue'], 'DC +24V': ['Blue']})
SEV = {'error': 0, 'warning': 1, 'review': 2, 'info': 3}

def skip_without_panels(script):
    """Exit 0 with one line when the job has no panels: the panel stages need pymupdf, a boards-only job does not."""
    if not PANELS:
        print(f'{script}: no panels in job.json, skipped'); sys.exit(0)

def require(module, package=None):
    """Import a package a stage needs, or exit with one line naming it and how to install it (no traceback)."""
    import importlib
    try:
        return importlib.import_module(module)
    except ImportError:
        sys.exit(f'{os.path.basename(sys.argv[0])}: the Python package {package or module} is not installed; '
                 f'install it with: python -m pip install {package or module}')

def path(*p): return os.path.join(OUT, *p)
def job_path(p): return p if os.path.isabs(p) else os.path.join(JOB, p)
def panel(p): return J['panels'][p]
def board(b): return J['boards'][b]
def role(p, key, default=None): return J['panels'][p].get(key, default)
def load(name): return json.load(open(path(name), encoding='utf-8'))
def dump(obj, name): json.dump(obj, open(path(name), 'w', encoding='utf-8'), indent=1, default=list)

def part(pn):
    """Facts for one part number: exact entry, else the first matching regex pattern (with captured
    groups available as {1}, {2} in string fields and as rating_group/curve_group)."""
    if not pn: return {}
    if pn in PARTS: return dict(PARTS[pn], pn=pn)
    for pat in PATTERNS:
        m = re.match(pat['regex'], pn)
        if m:
            d = {k: v for k, v in pat.items() if k != 'regex'}
            if 'rating_group' in pat: d['rating_a'] = float(m.group(pat['rating_group']))
            if 'curve_group' in pat: d['curve'] = m.group(pat['curve_group'])
            d['pn'] = pn
            return d
    return {}

def parts_of(dev):
    return [part(p) for p in (dev.get('pn') or []) if part(p)]

def first_part(dev):
    ps = parts_of(dev); return ps[0] if ps else {}

def kind(dev):
    return first_part(dev).get('kind')

def doc(pn_or_part, fallback='no datasheet recorded'):
    d = pn_or_part if isinstance(pn_or_part, dict) else part(pn_or_part)
    return d.get('doc') or fallback

def tag_loads(tag, panel_name):
    """Per-tag load overrides and tag-pattern loads from job.json (e.g. field devices whose part
    number is not in the panel BOM)."""
    for o in J.get('load_overrides', []):
        if o.get('tag') == tag and o.get('panel', panel_name) == panel_name:
            return (o['amps'], o.get('basis', 'job.json override'), o.get('estimate', False), o.get('transient', False))
    for o in J.get('tag_loads', []):
        if re.match(o['pattern'], tag) and o.get('panel', panel_name) == panel_name:
            p = part(o['part']) if o.get('part') else {}
            a = o.get('amps', p.get('dc_load_a'))
            if a is not None:
                basis = (o['basis'] + '; ' if o.get('basis') else '') + (p.get('doc') or '')
                return (a, basis or 'job.json tag_loads', o.get('estimate', p.get('estimate', False)), o.get('transient', p.get('transient', False)))
    return None

def io_kind(tag, dev=None):
    """DI/DO/AI/AO for a PLC I/O module: parts.json 'io', else the tag prefix."""
    p = first_part(dev or {}) if dev else {}
    if p.get('io'): return p['io']
    m = re.match(r'^(DI|DO|AI|AO)\d+$', tag or ''); return m.group(1) if m else None

def missing_roles():
    """Role tags the checks need; empty list when job.json is complete enough."""
    miss = [k for k in ('pe_bars', 'dc_commons') if not NETS.get(k)]
    if not NETS.get('disconnect'): miss.append('disconnect')
    return miss

def num(tag):
    m = re.search(r'(\d+)', tag or ''); return int(m.group(1)) if m else 0


def save_png(pix, fn):
    """Write a pymupdf Pixmap as PNG by overwriting the file in place.

    Pixmap.save() deletes an existing file first, which fails in folders where the session may
    write but not delete (e.g. a connected job folder before delete permission is granted)."""
    with open(fn, 'wb') as fh:
        fh.write(pix.tobytes('png'))
    return fn
