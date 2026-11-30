"""Compare two design_checks.csv files by (panel, severity, rule) counts.

  python regress.py <baseline.csv> <new.csv>

Use after changing a script: re-run a finished job and confirm nothing moved that should not.
Exit code 1 if counts differ.
"""
import csv, sys, collections
def counts(f):
    return collections.Counter((r['panel'], r['severity'], r['check']) for r in csv.DictReader(open(f, encoding='utf-8')))
a, b = counts(sys.argv[1]), counts(sys.argv[2])
diff = {k: (a[k], b[k]) for k in set(a) | set(b) if a[k] != b[k]}
print(f'baseline {sum(a.values())} findings, new {sum(b.values())}')
for k, (x, y) in sorted(diff.items()): print(f'  {k}: {x} -> {y}')
sys.exit(1 if diff else 0)
