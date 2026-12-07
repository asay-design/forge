# Forge

Build a product one feature at a time while you follow it closely: what will be built, how, where it stands, and why it was done that way, today and versions later. Claude drafts and explains; scripts run everything that needs no judgement; you decide and try.

| Step | You | Claude and Forge |
|---|---|---|
| 1 · Specification | Say what you want | Claude turns it into a requirement with verifiable criteria |
| 2 · Design | Review it, decide what is yours to decide, approve | Claude drafts the design, the decisions and the agent pipeline |
| 3 · Build | Watch it live, answer questions, rule on warnings | The runner launches agents in worktrees and runs the checks (no tokens) |
| 4 · Validation | Try the product, accept or report a problem | Accepting merges the work into your branch |
| 5 · Technical review | Read it, ask in the chat | Claude explains the build and updates *How it works* |

Everything lives in `.forge/`, a git repository of its own that the product repository never sees. Kits teach Forge each kind of project: `web`, `vivado-fpga`, `unity`, `blender`, or your own.

## Try the board (no tokens)

```bash
tools/demo.sh
```

Open http://127.0.0.1:7777. The demo project runs on a fake `claude`, so drafts, builds, explanations and the chat all work offline. It has a closed version 1.0, and a version 1.1 waiting for you to decide the reading speed, approve the design and watch the build.

The board has six views and one chat:
- **Status**: the current iteration, what waits on you, tokens against the budgets, the next feature.
- **Plan**: each iteration's requirement, design, decisions and pipeline; approve, redraft, drop.
- **Pipeline**: the live build. Agents and checks with state, loops, tokens and what each agent is doing now.
- **How it works**: the documented blocks of the product, now or as of any closed version.
- **Decisions**: yours, Claude's implementation choices (reopenable) and accepted warnings, with history and consultations.
- **Versions**: every version with its iterations, decisions and notes; compare two versions; the kit.
- **Chat**: every *Ask* button opens it with that element as context. Only a summary of each consultation is kept.
- **Detail**: Basic, Intermediate or Expert, defaulting to your profile.

## Use it in a project

Link the skill once:

```bash
mkdir -p ~/.claude/skills && ln -s path/to/forge/skills/forge ~/.claude/skills/forge
```

Then, in the project folder (a git repository with at least one commit):

```bash
python3 ~/.claude/skills/forge/scripts/forge.py init --kit web --goal "What this version is for"
python3 ~/.claude/skills/forge/scripts/forge.py board
```

Drafts, builds, explanations and the chat call `claude -p` with your account. Check it with `forge.py chat status`; if it isn't logged in, run `claude /login` once in a terminal.

A Forge v1 project: `forge.py migrate` (dry run), then `forge.py migrate --apply`.

## Layout

```
skills/forge/SKILL.md          what Claude does in a session
skills/forge/references/       iteration.md, kits.md, ledger-schema.md, formats.md
skills/forge/scripts/          forge.py (CLI) · ledger · iterations · runner · kits · chat · board_server
skills/forge/assets/           prompt templates
skills/forge/kits/             web, vivado-fpga, unity, blender, _lib
skills/forge/board/            the board (plain JS, no build step)
tests/                         pytest; tests/fake_claude.py stands in for claude -p
tools/demo.py, tools/demo.sh   the demo project
examples/weather-app/          a Forge v1 ledger, kept to test migrate
docs/TESTING.md                manual test plan
```

## Tests

```bash
python3 -m venv .venv && .venv/bin/pip install pytest pyyaml
.venv/bin/pytest
FORGE_TOOL_TESTS=1 .venv/bin/pytest -k real_tool    # also runs Vivado, Unity and Blender
```
