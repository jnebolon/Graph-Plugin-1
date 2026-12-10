---
name: __plugin__
description: __description__ Use when the user says "run the __plugin__ checks", "/__plugin__", or points at a folder of board graph bundles (folders with board-graph/builds.json) and asks for these checks.
---

# __title__

Script: `scripts/example_checks.py` (Python 3.9+, standard library only). It reads the latest PCB build of each board in `board-graph/builds.json` and writes `board-graph/__plugin__-findings.json`. It never changes `builds.json`, waivers or sign-offs.

## Steps

1. **Find the bundles.** The folder the user names, or the connected folder that holds them. The script searches up to three levels down for `board-graph/builds.json`. If none has one, say so: the board graphs come from the panel-review plugin (its pcb-graph skill), so that runs first.

2. **Run the script** on the user's computer, from the plugin's `skills/__plugin__/scripts/` folder (copy that folder next to the bundles if the plugin isn't reachable from there):
   ```
   python3 -I example_checks.py "<bundle or folder>"
   ```
   It prints one line per board: build, findings, waived.

3. **Report.** Read each `board-graph/__plugin__-findings.json`. For every open (not waived) finding, give the board, the part and pin, and what to do, in plain words. Say how many were waived.

4. **Ask** before anything else: the user decides which findings to waive. Waivers are the user's record; never write `waivers.csv` yourself.
