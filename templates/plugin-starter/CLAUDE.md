# CLAUDE.md: __plugin__

A Claude plugin that reads board graphs (`board-graph/builds.json`, written by the panel-review plugin) and writes its own findings next to them.

## Rules

1. **No customer data in the repo.** No drawings, job folders, board or job names, customer or people's names, local paths or internal ticket numbers, in code, docs, commit messages or pull requests. The sample in `tests/sample/` is made up; keep it that way.
2. **Job folders belong to the user.** Read `builds.json`, `waivers.csv` and `signoffs.csv`; never write them. Write only this plugin's own file, `board-graph/__plugin__-findings.json`.
3. **Every change is a release.** Branch, bump `version` in `.claude-plugin/plugin.json`, add a `CHANGELOG.md` entry, open a pull request, merge it once the tests pass.
4. **Run the tests** before you say it works: `python -m unittest discover -s tests -t tests`.
5. **The board graph format** is `docs/board-graph-format.md` in the panel-review repo. `skills/__plugin__/scripts/boardgraph/bgcore.py` is a copy of its helpers: to update it, copy the newer file from panel-review and rerun the tests.
