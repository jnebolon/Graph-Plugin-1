"""Render a schematic sheet (or one grid zone of it) to PNG so a finding can be checked by eye.

  python render.py <panel> <sheet> [zone like 4H] [--scale 3]

Writes <work>/render/<panel>_s<sheet>[_<zone>].png and prints the path. Look at the image before
reporting any finding that depends on how a connection is drawn.
"""
import sys, os
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import cfg, pymupdf
from extract import COLS

args = [a for a in sys.argv[1:] if not a.startswith('--')]
scale = float(sys.argv[sys.argv.index('--scale') + 1]) if '--scale' in sys.argv else 3.0
if '--scale' in sys.argv: args = [a for a in args if a != sys.argv[sys.argv.index('--scale') + 1]]
panel, sheet = args[0], int(args[1]); zone = args[2] if len(args) > 2 else None
doc = pymupdf.open(cfg.job_path(cfg.panel(panel)['schematic'])); pg = doc[sheet - 1]
clip = None
if zone:
    row = int(''.join(c for c in zone if c.isdigit())); col = COLS.index(''.join(c for c in zone if c.isalpha()).upper())
    x0 = 6 + 81.2 * col; y0 = 13 + 72 * (row - 1)
    clip = pymupdf.Rect(max(0, x0 - 120), max(0, y0 - 90), min(pg.rect.x1, x0 + 81.2 + 120), min(pg.rect.y1, y0 + 72 + 90))
os.makedirs(cfg.path('render'), exist_ok=True)
out = cfg.path('render', f'{panel}_s{sheet}' + (f'_{zone}' if zone else '') + '.png')
cfg.save_png(pg.get_pixmap(matrix=pymupdf.Matrix(scale, scale), clip=clip), out)
print(out)
