# Kits

A kit is what Forge knows about one kind of project. It is a folder:

```
kits/<name>/kit.yaml          # the definition below
kits/<name>/<scripts>         # check drivers and result readers
kits/_lib/                    # shared readers (JUnit/NUnit) and the result format
```

## Where kits live

1. `<skill>/kits/` — shipped: `web`, `vivado-fpga`, `unity`, `blender`.
2. `~/.forge/kits/` — yours; a kit here with the same name wins.
3. `.forge/kit/<name>/` — the project's pinned copy. `forge.py kit use <name>` copies it (with `_lib`) and records name, version and a hash in `forge.yaml`. Runs only use this copy, so an iteration can be repeated months later. `forge.py kit upgrade` shows the differences; `--apply` takes the new version and commits the change.

## kit.yaml

| Field | Meaning |
|---|---|
| `name`, `version`, `area`, `description` | `area` picks the profile level that sets the detail depth |
| `tools` | `{name: [candidates]}`: names on PATH, paths relative to the product, or absolute globs. `forge.yaml → tools` overrides |
| `settings` | Defaults; the project's `forge.yaml → kit.settings` overrides them |
| `ignore` | Generated files never committed from an agent's worktree |
| `agent_commands` | Shell commands agents may run without asking (`Bash(<cmd>:*)`) |
| `test_rules` | Extra rules for test writers in this kind of project |
| `checks.<name>` | `command` (argv with `{root}` `{out}` `{kit}` `{python}` `{settings_file}` `{settings.x}` `{<tool>}`), `reader`, `reader_settings`, `ok_exit`, `timeout`, `description` |
| `pipelines.<template>` | `description`, `agents` (id, name, role, owns, after, model, effort), `checks` (id, name, kind script, run, feeds) |
| `validation_media` | How the user tries the result (step 4) |
| `explain_with` | Angles for explanations (step 5) |
| `user_decisions` | Topics that are always the user's to decide |
| `needs_approval` | Steps that need the user's OK (programming a board, deploying) |
| `weak_at` | Work Claude does poorly here; the draft suggests `assignee: user` |
| `estimates` | Tokens per block type, used by the budget check |
| `try` | `label`, `url` (with `{port}`), `commands` (first that applies: `setting`, `file`, `command`). The board uses it for Try it (a build waiting for validation, from its run worktree) and for Run (any version, from a detached checkout at the commit the version recorded on close). A kit without `try` has no Run button: for hardware flows (Vivado) what a version shipped is its reports and bitstream, not something to start |

## Readers

A reader is run as `python3 <reader> --out OUT --root ROOT --log LOG --settings JSON` and prints:

```json
{"tests": [{"id", "status": "passed|failed|skipped|error", "message"}],
 "metrics": {}, "warnings": [{"tool_id", "file", "line", "text", "severity"}], "media": [], "errors": []}
```

Forge maps each test to a criterion by its name (`test_REQ_001_b_…` → `REQ-001.b`). A warning is new until a `warning` decision accepted it (keyed by tool id and file name).

## Shipped kits

| Kit | Checks | Notes |
|---|---|---|
| `web` | `tests`: pytest with JUnit | Playwright tests run through pytest too |
| `vivado-fpga` | `sim`: xvlog/xelab/xsim per `tb/tb_*.sv`, results from `FORGE_TEST PASS|FAIL <name>` lines · `impl`: non-project synthesis (and route), timing, utilisation, warnings | Needs `kit.settings.part` and `top`. The simulator needs the system GCC (`/usr/bin/gcc`). Vivado's launcher needs `en_US.UTF-8`; the kit builds it into `~/.forge/locale` if missing |
| `unity` | `tests`: `unity test --mode EditMode --report-format junit` | Compiler warnings come from `Logs/Editor.log` |
| `blender` | `checks`: `blender_tests/test_*.py` inside Blender, one fresh scene each · `preview`: renders a frame | Python warnings become Forge warnings |

## Writing a kit

Copy the closest one to `~/.forge/kits/<new>/`, change the checks and the reader, and try it with `forge.py kit use <new>` and `forge.py kit check` on a sample project. A check that works from the command line works in Forge.
