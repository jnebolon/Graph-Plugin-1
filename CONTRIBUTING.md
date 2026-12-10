# Contributing to panel-review

This guide is for anyone changing the plugin, adding a skill or a check rule, or building another plugin that reads the same board graphs. Read it once end to end; after that, the sections work as a checklist.

If you use Claude Code, it reads `CLAUDE.md` in this repo automatically, which points back here.

## 1. What the plugin is

panel-review is a Claude plugin: a folder of **skills** (Markdown instructions Claude follows) and **Python scripts** the skills run. Nothing runs on its own. A user says "set up a panel review" or "check this PCB", Claude picks the matching skill, follows its steps, and runs the scripts on the user's job folder.

It covers two kinds of design:

- **Control panels**: Zuken E3.series schematic PDFs and BOMs. Five stages: setup, parts, graph, checks, report.
- **PCBs**: Altium `.SchDoc` sheets, with the netlist and BOM when present. Setup, graph, checks.

Both end in the same place: a **board graph** (`board-graph/builds.json` in the job folder). The board graph is the contract between this plugin and anything else that reads its results, such as the board viewer or a colleague's own plugin. Its format is written down in [`docs/board-graph-format.md`](docs/board-graph-format.md).

## 2. Layout

```
.claude-plugin/plugin.json         plugin manifest: name, version, description (bump version on every release)
.claude-plugin/marketplace.json    lets this repo be added as a plugin marketplace
CLAUDE.md                          rules for Claude Code sessions working in this repo
CONTRIBUTING.md                    this guide
CHANGELOG.md                       one entry per version
tests/                             tests on made-up sample jobs (tests/README.md)
.github/workflows/tests.yml        runs the tests on every pull request
README.md                          what the plugin does, for users
docs/board-graph-format.md         the builds.json format (core, panel extension, sibling files)
tools/package.py                   builds dist/panel-review-<version>.plugin
tools/new_plugin.py                starts a new plugin of your own from templates/plugin-starter (section 10)
templates/plugin-starter/          the starter plugin new_plugin.py copies (never ships)
skills/
  panel-review/                    the shared method, plus everything the other skills use:
    SKILL.md                         the review method and stage order
    references/                      longer reference text the skills point to (job config, check catalogue, ...)
    templates/                       starting files for job.json, parts.json, findings_manual.json
    scripts/                         all Python, shared by every skill
      boardgraph/                    board-graph writers and readers (panel -> board graph, viewer, shared analyses)
        bgcore.py                      the shared library: read builds, pick the latest, make findings, apply waivers
      olefile/                       vendored reader for Altium files (BSD licence)
  panel-setup|parts|graph|checks|report/   one skill per panel stage
  pcb-graph/  pcb-checks/          PCB board graph and PCB design findings
  board-viewer/                    the board graph viewer
```

Only `.claude-plugin/plugin.json`, `README.md` and `skills/` ship in the plugin. `docs/`, `tools/`, `templates/`, `tests/`, `CLAUDE.md` and this guide stay in the repo.

### Where each skill's work happens

| Skill | Script entry point | Reads | Writes (in the job folder) |
|---|---|---|---|
| panel-setup | `intake.py` | the folder's files | `intake.json`, `job.json` (Claude also writes `_panel-review/survey.md`) |
| panel-parts | `bom_parts.py`, `ds_coverage.py`, `ds_verify.py` | job.json, BOMs, PDF Swallow | `parts.json`, `datasheets.csv`, `specs/` |
| panel-graph | `run_all.py graph` | drawings, job.json, parts.json | `_panel-review/work/*` |
| panel-checks | `run_all.py checks` | the panel graph | `_panel-review/work/*`, `findings_manual.json` (Claude) |
| panel-report | `run_all.py outputs` | everything above | `_panel-review/deliver/*`, `board-graph/builds.json` |
| pcb-graph | `pcb_graph.py` | `.SchDoc`, netlist, BOM | `board-graph/builds.json` (append only) |
| pcb-checks | `pcb_checks.py` (+ `altium_pcb.py`) | builds.json, waivers.csv; the board's .PcbDoc and DRC report when present | `board-graph/findings.json`, `design_checks.csv` |
| board-viewer | `boardgraph/board_viewer.py` | every builds.json under a folder | `board_graph_viewer.html` |

Panel scripts find the job through `PANEL_JOB` or `--job <folder>` and load it through `cfg.py`, which reads `job.json` when it is imported. PCB scripts take the bundle folder as an argument and do not use `cfg.py`.

## 3. Setting up

- Python 3.9 or newer. Panel scripts need `pymupdf` and `openpyxl` (`pip install pymupdf openpyxl`). PCB scripts and the board viewer need only the standard library.
- Clone the repo. To try your working copy in Claude, add your clone or fork as a plugin marketplace (Claude Code: `/plugin marketplace add <path or owner/repo>`), or build a file with `python tools/package.py` and upload it.
- If your team plans the work in a shared ledger, its own onboarding page says how to get access and gives you a `CLAUDE.local.md` to put in the root of your clone. That file is gitignored and Claude Code reads it after `CLAUDE.md`, so the ledger's location and your setup stay off this public repo. Ledger numbers stay in the ledger too, and that includes commit messages and pull request text: the ledger links to the pull request, not the other way round.
- The plugin needs the PDF Swallow connector in the organization that runs it (panel-parts and pcb-graph use it for datasheets). Scripts that only read drawings and graphs run without it.

## 4. Running it on a job

Use a copy of a job folder, never the only copy. The scripts never change supplied drawings, but they do write into the folder.

**Panel job** (a folder with `job.json`):
```
python skills/panel-review/scripts/run_all.py --job <job folder> all
```
Stages can run alone: `graph`, `checks`, `outputs`. Results land in `<job>/_panel-review/deliver/`.

**PCB bundle** (a folder with `.SchDoc` sheets and a `job.json` from panel-setup):
```
python -I skills/panel-review/scripts/pcb_graph.py <bundle> [--board <name>] [--append]
python -I skills/panel-review/scripts/pcb_checks.py <bundle or folder of bundles>
```
`pcb_graph.py` writes build 1 when there is no `builds.json`, and otherwise only compares with the last build unless you pass `--append`.

**Viewer** over a folder of bundles and panel jobs:
```
python -I skills/panel-review/scripts/boardgraph/board_viewer.py <folder> --out <file.html>
```

## 5. Common changes

### Change what Claude does in a stage
Edit that stage's `SKILL.md`. Keep the steps numbered and say plainly where Claude must stop and ask the user (the existing skills mark those **Ask**). Long reference material goes in `skills/panel-review/references/` and the skill points to it.

### Add a skill
1. Make `skills/<name>/SKILL.md` with front matter:
   ```
   ---
   name: <name>
   description: <what it does and the phrases that should trigger it, e.g. "check this PCB", "/<name>">
   ---
   ```
   Claude chooses skills by the description, so list the words users actually say.
2. Put scripts in `skills/panel-review/scripts/` (shared) and refer to them from the skill as `../panel-review/scripts/<file>.py`.
3. Add the skill to the table in `README.md`.

### Add a panel check rule
Panel rules live in `checks.py` (wiring, protection, safety), `dschecks.py` (datasheet facts) and `review.py` / `deep.py`. Each rule appends a finding with a severity (`error`, `warning`, `review`, `info`), a rule name and a message that says what is wrong, where, and what to do. Add the rule to `skills/panel-review/references/check-catalogue.md` with its code basis.

### Add a PCB check rule
PCB rules live in `pcb_checks.py`. Each rule is one `F.add(rule, severity, detail, subject, inputs, ref=/net=/...)` call (it builds the finding with `bgcore.finding`) inside `connectivity`, `signals`, `power` or `bom_text`. Register the rule in `CAT` (its category and basis). The `subject` becomes the finding's `subject_key`, which is what a waiver names, so keep it stable: changing it un-waives findings users already accepted. Read only the board-graph core (see the format spec) so the rule works on builds from every writer.

### Change the board graph
Read [`docs/board-graph-format.md`](docs/board-graph-format.md) first. Code that reads builds, picks the latest one, makes findings or applies waivers goes through `boardgraph/bgcore.py`, so every reader agrees; change it there, not in a copy. Adding a field is fine. Renaming or removing a core field, or changing what a value means, breaks other readers: raise it with the maintainers first, bump the schema version, and say so in the CHANGELOG. Domain-only data (wiring, panel config, anything a PCB does not have) goes under `graph.ext.<domain>`, not in the core. After a graph change, rebuild the board viewer and check it still opens your test jobs.

## 6. Rules that always apply

- **No customer data in the repo.** It is public. No drawings, job configs, board or job names, customer or people's names, email addresses, local paths or internal ticket numbers anywhere under `skills/`, and none in commit messages or pull request text either. `.gitignore` blocks the usual job files; it does not catch names typed into code or docs. Use made-up names in examples.
- **Never change the user's records.** Scripts may write their own outputs. They must not rewrite supplied drawings, and they must treat `builds.json` (beyond appending a new build), `waivers.csv`, `signoffs.csv` and the other board-graph records as read-only.
- **Python 3.9+.** No 3.10+ syntax (no `match`, no `X | Y` type unions at runtime, no backslashes inside f-string expressions). Check with `python -m py_compile skills/panel-review/scripts/*.py skills/panel-review/scripts/boardgraph/*.py` on the oldest Python you support.
- **Standard library first.** A new dependency must be worth asking every user to install. Small pure-Python libraries can be vendored with their licence, as `olefile/` is.
- **UTF-8 everywhere.** Open files with `encoding='utf-8'`; Windows consoles default to cp1252.
- **Plain language** in skills, findings and reports. Findings are read by build engineers, not programmers.

## 7. Checking your change

1. Run the tests (standard library only; GitHub also runs them on every pull request):
   ```
   python -m unittest discover -s tests -t tests -v
   ```
   They use made-up sample jobs in `tests/sample/`. When a change is meant to alter results, update `tests/expected/` and say so in the pull request (`tests/README.md`). If you have PCB bundles on your computer, also run the optional local regression there (`PANEL_REVIEW_BUNDLES`, same README).
2. Run the changed stage on at least one panel job and one PCB bundle you have a baseline for, and compare:
   ```
   python skills/panel-review/scripts/regress.py <baseline design_checks.csv> <job>/_panel-review/deliver/design_checks.csv
   ```
   Every baseline finding must still appear (by panel, severity and rule). New findings are fine if you meant them; say so in the pull request. For PCB changes, compare parts, nets, pins and cross-checks of each rebuilt board against the previous build (pcb_graph.py's compare report does this), and the findings count per bundle.
3. Reference jobs (drawings, job.json, parts.json, findings_manual.json and a baseline design_checks.csv) are customer data and never go in this repo. Keep them in your team's shared location and say in the pull request which ones you ran, without naming customers.

## 8. Releasing

1. Branch from `main` (`feat/<topic>` or `fix/<topic>`).
2. Make the change and check it (section 7).
3. Bump `version` in `.claude-plugin/plugin.json`: patch for fixes and docs, minor for new behaviour, and say in the CHANGELOG when a change affects what users see in their job folders.
4. Add a `CHANGELOG.md` entry: version, date, one line of what it is for, then what changed per file and how it was validated.
5. Open a pull request against `main`. Say what you ran it on and what changed in the results.
6. Wait for the **tests** check on the pull request to pass. That check is the gate: once it is green you may approve and merge your own pull request; no second reviewer is required. Ask someone else to look first when the change touches the board-graph core, `bgcore.py`, or how waivers match, because other readers depend on those.
7. After merge, users get it by syncing the marketplace or by a new `.plugin` file (`python tools/package.py`).

## 9. Installing

- **From the repo:** add this repository as a plugin marketplace in Claude (Organization settings → Plugins & skills, or `/plugin marketplace add <owner>/<repo>` in Claude Code), then install `panel-review`.
- **As a file:** `python tools/package.py` and upload `dist/panel-review-<version>.plugin`.

## 10. Building your own plugin on the board graph

You can add a skill to this plugin (section 5), or start a plugin of your own that reads the board graphs this one writes. For your own:

```
python tools/new_plugin.py ../emc-checks --name emc-checks --description "EMC checks on PCB board graphs" --with-viewer
```

That makes a new folder (outside this repo; make it its own git repository) with:

- `.claude-plugin/plugin.json`, `marketplace.json`, `README.md`, `CHANGELOG.md`, and a `CLAUDE.md` with the same rules as here;
- `skills/emc-checks/SKILL.md` and `scripts/example_checks.py`, one working rule (an IC power pin with no decoupling capacitor) that reads the latest PCB build, writes its own `board-graph/emc-checks-findings.json` and honours the user's waivers;
- `scripts/boardgraph/bgcore.py`, a copy of this repo's shared library (plus the viewer with `--with-viewer`), with `SOURCE.txt` saying which panel-review version it came from;
- `tests/` with a copy of the made-up sample board and a test for the example rule, and a GitHub workflow that runs them;
- `tools/package.py` to build a `.plugin` file.

Run its tests (`python -m unittest discover -s tests -t tests`), then replace the example rule with your own. To pick up a newer `bgcore.py` later, copy it over from this repo and update `SOURCE.txt`.

Whatever you build, keep to the contract:

1. The format: [`docs/board-graph-format.md`](docs/board-graph-format.md). Read the latest build of each board (`bgcore.latest`), use the core fields, ignore `ext` blocks you do not know.
2. Findings that waivers can match: the finding shape in the spec (`bgcore.finding`, `bgcore.apply_waivers`).
3. Leave the user's records alone: write your own files next to `builds.json`, never into it, `waivers.csv` or `signoffs.csv`.

`skills/panel-review/scripts/boardgraph/shared_analyses.py` is a small example of a reader that runs on both PCB and panel graphs.
