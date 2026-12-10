# Tests

Standard library only: nothing to install.

```
python -m unittest discover -s tests -t tests -v
```

GitHub runs the same command on every pull request (Python 3.9 and 3.13 on Linux, 3.13 on Windows).

## What is here

| File | Checks |
|---|---|
| `test_compile.py` | Every script compiles on the running Python (3.9 in CI catches newer syntax). |
| `test_layout_checks.py` | Made-up records: a net label joins the same-named power port on its sheet (and is reported when there is none); DRC short-circuit lines judged by net and plating (non-plated hole, two nets, one net, pad not found, .html report); and `pcb_checks.layout` reporting where the layout and the schematic reading disagree. |
| `test_pcb_checks.py` | `pcb_checks.py` on the sample board: the expected findings, each planted fault found, waivers applied (a revoked one not), the finding shape, and that `builds.json` and `waivers.csv` are left alone. |
| `test_board_graph.py` | Both samples follow the core in `docs/board-graph-format.md`; the panel-to-board-graph conversion gives the expected build; the viewer embeds both samples and links datasheets from datasheets.csv; the shared analyses run. `core_problems()` is a small checker you can point at any build. |
| `test_bgcore.py` | The shared library `bgcore.py`: latest build per board, domain filter, finding shape and hash, waiver matching (revoked ones ignored), reading the sample bundles. |
| `test_starter.py` | `tools/new_plugin.py` makes a plugin with no placeholders left, the same `bgcore.py`, and tests that pass. |
| `test_local_bundles.py` | Optional, on real boards on your own computer (below). Skipped otherwise. |
| `sample/` | Made-up jobs, written by `sample/make_sample.py`: `sample-pcb` (one board with a fault planted for most PCB rules, and two waivers) and `sample-panel` (one panel as the panel review leaves it). |
| `expected/` | The results the samples should give. |

The samples are invented. No customer design, board or job is in this folder, and none may be added: the repo is public.

## When a test fails

- **You didn't mean to change the results:** your change broke something. The message says what differs.
- **You meant to** (a new rule, a changed severity): rerun with `UPDATE_EXPECTED=1` to rewrite `expected/`, check the diff of `expected/` is exactly what you meant, and say so in the pull request.
  ```
  UPDATE_EXPECTED=1 python -m unittest discover -s tests -t tests
  ```
  (PowerShell: `$env:UPDATE_EXPECTED=1; python -m unittest discover -s tests -t tests; Remove-Item Env:UPDATE_EXPECTED`)
- **To add a case:** edit `sample/make_sample.py` (not the JSON it writes), run it, then update `expected/` as above.

## Regression on your own boards

Real boards stay on your computer. Point the optional tests at a folder of PCB bundles:

```
PANEL_REVIEW_BUNDLES="<folder of bundles>" python -m unittest discover -s tests -t tests -p "test_local*" -v
```

(PowerShell: `$env:PANEL_REVIEW_BUNDLES="<folder>"` first.)

Each bundle is copied to a temp folder first; nothing is written into yours. For every bundle the tests check that `pcb_checks.py` gives the same findings as the bundle's `findings.json`, and that rebuilding the board graph from its files gives the same parts, net membership and cross-checks as the newest build `pcb_graph.py` wrote. Run this before a pull request that touches the PCB readers or rules, and say in the pull request how many bundles passed, without naming them.

Panel jobs need drawings and Python packages (`pymupdf`, `openpyxl`); check them with `regress.py` as `CONTRIBUTING.md` describes.
