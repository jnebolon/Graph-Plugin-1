# Working on panel-review

## Layout

```
.claude-plugin/plugin.json        plugin manifest (bump "version" on every release)
.claude-plugin/marketplace.json   lets this repo be added as a plugin marketplace
skills/panel-review/              method, references, scripts, templates (shared)
skills/panel-setup|parts|graph|checks|report/   one skill per review stage
tools/package.py                  builds dist/panel-review-<version>.plugin
CHANGELOG.md
```

## Making a change

1. Branch from `main`.
2. Edit the skill text or scripts. Keep the plugin org-neutral: no customer names, people, emails, paths or issue numbers in anything under `skills/`.
3. If you touched a script, run it on a reference job and compare with its baseline:
   ```
   python skills/panel-review/scripts/run_all.py --job <job folder> all
   python skills/panel-review/scripts/regress.py <baseline design_checks.csv> <job>/_panel-review/deliver/design_checks.csv
   ```
   Every baseline finding must still appear (by panel, severity and rule). New findings are fine if you meant them; say so in the pull request.
4. Scripts must run on Python 3.9+ (no 3.12-only syntax such as backslashes inside f-string expressions). Check with `python -m py_compile skills/panel-review/scripts/*.py` on the oldest Python you support.
5. Bump `version` in `.claude-plugin/plugin.json` and add a CHANGELOG entry.
6. Open a pull request.

## Installing

- **From the repo:** add this repository as a plugin marketplace in Claude (Organization settings → Plugins & skills, or `/plugin marketplace add <owner>/panel-review` in Claude Code), then install `panel-review`.
- **As a file:** `python tools/package.py` and upload `dist/panel-review-<version>.plugin`.

The plugin needs the PDF Swallow connector in the organization that uses it; it does not ship one.

## Reference jobs

Customer drawings and job configs never go in this repo. Keep reference jobs (drawings, job.json, parts.json, findings_manual.json and a baseline design_checks.csv) in a shared location and note it in the pull request.
