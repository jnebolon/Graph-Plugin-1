"""Build dist/<name>-<version>.plugin (a zip of the plugin) from the repo.

    python tools/package.py

Name and version come from .claude-plugin/plugin.json. Includes plugin.json, README.md and skills/
(files git tracks); leaves out the marketplace file, tools/, tests/ and anything git ignores.
"""
import json, os, subprocess, zipfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
meta = json.load(open(os.path.join(ROOT, '.claude-plugin', 'plugin.json'), encoding='utf-8'))
files = subprocess.run(['git', 'ls-files'], cwd=ROOT, capture_output=True, text=True, check=True).stdout.split('\n')
keep = [f for f in files if f in ('README.md', '.claude-plugin/plugin.json') or f.startswith('skills/')]
os.makedirs(os.path.join(ROOT, 'dist'), exist_ok=True)
out = os.path.join(ROOT, 'dist', f"{meta['name']}-{meta['version']}.plugin")
with zipfile.ZipFile(out, 'w', zipfile.ZIP_DEFLATED) as z:
    for f in keep:
        z.write(os.path.join(ROOT, f), f)
print(out, len(keep), 'files')
