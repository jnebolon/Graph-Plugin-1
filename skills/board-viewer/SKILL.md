---
name: board-viewer
description: Opens the board graph viewer, one HTML page that shows PCB board graphs and control-panel graphs side by side (summary, components, nets, neighbourhood, findings, where-used, wires). Use when the user says "open the board graph viewer", "show the board graphs", "load the viewer", "/board-viewer", or wants to browse or compare builds.json bundles.
---

# Board graph viewer

The panel-report stage (`run_all.py outputs`) already writes a panel job's `board-graph/builds.json` and refreshes the viewer in the job's parent folder after every review. Run this skill to open the viewer, to build it for another folder, or after the scripts ran in the cloud.

One self-contained HTML file with the latest build of every board and panel embedded. It reads the shared board-graph core (`components`, `pins`, `nets`, `erc.findings`), so PCB bundles (`domain: pcb`, or older `board-graph/0` builds) and panel jobs (`domain: panel`) open in the same page. It also has a **Load builds.json** button, so one copy can open any other bundle later without Claude.

Scripts: `../panel-review/scripts/boardgraph/` (plain Python 3.9+, standard library only).

| File | Does |
|---|---|
| `board_viewer.py` | Finds bundles, refreshes panel jobs, writes the viewer. The one to run. |
| `board_viewer_template.html` | The viewer page; `__DATA__` is replaced by the boards. |
| `make_viewer.py` | Embeds the latest build of each board into the template; shows `board-graph/findings.json` (pcb-checks) in place of the build's own findings when it is for the same build; adds each part's datasheets from the bundle's `datasheets.csv` (PDF Swallow document number, and a link to the PDF when it is in the bundle's `specs/`). |
| `panel_to_board_graph.py` | Writes a panel review (`_panel-review/deliver/`) as `<job>/board-graph/builds.json`. |
| `shared_analyses.py` | Inventory, net membership, where-used, findings + waivers, connectivity checks, as Markdown. |

## Steps

1. **Pick the folder.** Use the folder the user names; otherwise the connected folder that holds the bundles (for example the `pcbbundles` folder, or a single job folder). A bundle is any folder up to three levels down with `board-graph/builds.json`. A panel job is a folder with `job.json` and `_panel-review/deliver/*_panel_graph.json`.

2. **Run on the user's computer.** With `device_bash`, check `python3 --version` (or `python`). Copy `scripts/boardgraph/` into `<folder>/_board-viewer/tools/` (stage it under the project files and commit it with `device_commit_files`; skip when the copy there is already the same). Then, from the folder:
   ```
   python3 -I _board-viewer/tools/board_viewer.py . --list
   python3 -I _board-viewer/tools/board_viewer.py .
   ```
   `--list` shows the bundles found and any panel job that will be converted. Tell the user in one line when a panel job's `board-graph/builds.json` is about to be written or refreshed. If the computer has no Python, stage each `board-graph/builds.json` (and `waivers.csv` if present) into the cloud workspace with the same folder layout, run there, and commit the HTML back.

3. **What the script writes.**
   - `<folder>/board_graph_viewer.html` (or `--out <file>`).
   - `<job>/board-graph/builds.json` for a panel job, only when it is missing or older than the panel review outputs. Use `--no-convert` to skip this.
   - Nothing else. Datasheets come from the bundle's `datasheets.csv` (written by the datasheet step); the Components tab gets a Datasheet column and a part's details link to its PDF in `specs/`. Local links are relative, so keep the HTML in the folder it was written to. To link the library instead (works from any copy, including a published one), pass `--datasheet-url` with the library's document address, `{doc}` standing for the document number or `{doc_id}` for the `doc_id` column; or set it once as `datasheet_url` in the bundle's job.json.
   - It never writes a `builds.json` that holds a PCB build, never writes inside `_panel-review/`, and never touches the drawings.

4. **Open it.** Give the user the path to the HTML; double-clicking opens it in a browser. When the user wants it in Claude or to share it, publish the file as a private artifact with `publish_files` (title "Board graph viewer"), or republish the existing one if the user has it; say it starts private.

5. **Optional report.** When the user asks what is in the boards or how they compare, run `shared_analyses.py <bundle> [<bundle> ...]` the same way and summarise the Markdown it prints.

6. **Hand over** in two lines: the boards loaded (name and domain), the file path or artifact link, and any panel job that was converted.

## Rules

- Do not edit PCB bundles or their `builds.json`, `waivers.csv`, `proposals`, `net_annotations`, `revision_attestations` or `signoffs` files.
- Do not drop wire, jumper or cable data from panel builds; the viewer's Wires tab reads `ext.panel.wires`.
- If a bundle's `builds.json` will not load, name the bundle and the error, and build the viewer from the rest.
- The viewer is a snapshot. After a new build or panel review, run the skill again to refresh it.
