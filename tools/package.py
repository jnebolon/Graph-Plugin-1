"""Build dist/<name>-<version>.plugin, a zip of the plugin; name and version come from plugin.json.

    python tools/package.py

Includes .claude-plugin/plugin.json, README.md and skills/; leaves out the
marketplace file, tools/, tests and anything ignored by git.
"""
import json, os, zipfile, subprocess

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
meta = json.load(open(os.path.join(ROOT, '.claude-plugin', 'plugin.json'), encoding='utf-8'))
ver = meta['version']
files = subprocess.run(['git', 'ls-files'], cwd=ROOT, capture_output=True, text=True, check=True).stdout.split()
keep = [f for f in files if f == 'README.md' or f == '.claude-plugin/plugin.json' or f.startswith('skills/')]
os.makedirs(os.path.join(ROOT, 'dist'), exist_ok=True)
out = os.path.join(ROOT, 'dist', f"{meta['name']}-{ver}.plugin")
with zipfile.ZipFile(out, 'w', zipfile.ZIP_DEFLATED) as z:
    for f in keep:
        z.write(os.path.join(ROOT, f), f)
print(out, len(keep), 'files')
