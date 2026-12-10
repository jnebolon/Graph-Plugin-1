# __title__

__description__

A Claude plugin built on board graphs: the `board-graph/builds.json` files the panel-review plugin writes for PCB boards and control panels. It reads them and writes its own findings next to them; it never changes them.

## Skills

| Skill | Say | Does |
|---|---|---|
| `__plugin__` | "run the __plugin__ checks" | Runs `example_checks.py` on every board graph in a folder and reports the findings |

## Layout

```
.claude-plugin/plugin.json              name, version, description
skills/__plugin__/SKILL.md              what Claude does, step by step
skills/__plugin__/scripts/example_checks.py   the checks (replace the example rule with yours)
skills/__plugin__/scripts/boardgraph/bgcore.py  board graph helpers, copied from panel-review
tests/                                  tests on a made-up sample board (python -m unittest discover -s tests -t tests)
tools/package.py                        builds dist/<name>-<version>.plugin
```

## Making it yours

1. Replace the rule in `check()` in `example_checks.py`. Each finding comes from `bgcore.finding(rule, severity, detail, subject, inputs, ref=..., net=...)`. Severity is `error`, `warning` or `info`. The subject (`ref=U3;pin=4`) must stay the same from one build to the next, because waivers name it.
2. Update the expected results in `tests/test_example_checks.py` and the skill's steps in `SKILL.md`.
3. Bump the version, add a CHANGELOG entry, open a pull request.

## Installing

Add this repository as a plugin marketplace in Claude (Organization settings → Plugins & skills, or `/plugin marketplace add <owner>/<repo>` in Claude Code) and install `__plugin__`, or build a file with `python tools/package.py` and upload it.
