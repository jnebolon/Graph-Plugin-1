# CLAUDE.md: panel-review plugin

Shared instructions for Claude Code sessions in this repo. Everyone who clones it gets this file, so it holds no personal or company-internal details. Put those (shared drives, ledger locations, local paths, your own workflow) in `CLAUDE.local.md` next to this file; it is gitignored and Claude Code reads it after this one.

## What this repo is

A Claude plugin that reviews control-panel designs (E3.series PDFs) and PCB designs (Altium `.SchDoc`) and writes each design's connectivity as a board graph (`board-graph/builds.json` in the job folder). Skills are in `skills/`, every script is in `skills/panel-review/scripts/`.

Before changing anything, read:
- `CONTRIBUTING.md`: layout, how to run a job, how to add a skill or a check rule, how to check and release a change.
- `docs/board-graph-format.md`: the builds.json format, before touching anything that writes or reads a board graph. Reading builds, picking the latest, making findings and applying waivers go through `skills/panel-review/scripts/boardgraph/bgcore.py`.

## Hard rules

1. **The repo is public.** Never commit customer drawings, job folders, job.json/parts.json, board or job names, customer or people's names, email addresses, local paths, internal hostnames or IP addresses, or internal ticket numbers. That covers code, docs, examples, commit messages and pull request text. Use made-up names in examples. If a change needs real data to test, keep the data outside the repo and describe it without naming it.
2. **Job folders belong to the user.** Treat supplied drawings and the board-graph records (`builds.json` beyond appending a new build, `waivers.csv`, `signoffs.csv`, and the other CSVs in `board-graph/`) as read-only unless the user says otherwise. Work on a copy when testing.
3. **Every change ships as a release.** Branch from `main`, bump `version` in `.claude-plugin/plugin.json`, add a `CHANGELOG.md` entry, open a pull request. Don't push to `main`. Once the tests check passes you may merge your own pull request (`CONTRIBUTING.md` section 8).
4. **Check before you claim it works.** Run `python -m unittest discover -s tests -t tests`, then rerun the changed stage on a job you have a baseline for and compare (`CONTRIBUTING.md` section 7). Report what you ran and what changed.
5. **Keep the board-graph core stable.** New fields are fine; renaming, removing or redefining a core field needs a schema version bump and a CHANGELOG note. Domain-only data goes under `graph.ext.<domain>`.
6. **Plain language** in skills and findings: they are read by engineers who build the hardware.

## Working style

- Scripts: Python 3.9+, standard library where possible, `encoding='utf-8'` on every file open.
- Skills: numbered steps; mark the points where Claude must stop and ask the user.
- Don't hand the user a `.plugin` file unless they ask; the marketplace sync is the normal route.
