# Forge

Build a product one feature at a time while you follow it closely: what will be built, how, where it stands, and why it was built that way, today and several versions later. Claude drafts and explains. Scripts run everything that needs no judgement. You decide and try the result.

| Step | You | Claude and Forge |
|---|---|---|
| 1 · Specification | Say what you want, in your words | Claude turns it into requirements with verifiable criteria. When one answer would reshape everything, Claude asks that question first |
| 2 · Design | Review it, decide what is yours to decide, approve | Claude drafts the design, the decisions (yours and its own) and the agent pipeline |
| 3 · Build | Watch it live, answer questions, approve test changes | The runner launches headless agents in their own worktrees and runs the kit's checks, which spend no tokens |
| 4 · Validation | Try the build, look at what the tests saw, accept it or report a problem | Accepting merges the work into your branch. An issue stays open until you see it gone |
| 5 · Technical review | Read it, ask in the chat | Claude explains the build and updates *How it works* |

Everything lives in `.forge/`, a git repository of its own that the product repository never sees. Kits teach Forge each kind of project: `web`, `vivado-fpga`, `unity`, `blender`, or one you write.

## Requirements

- Python 3.10+ with PyYAML, and git
- [Claude Code](https://claude.com/claude-code) (`claude` on PATH, or the desktop app's bundled CLI), logged in once with `claude /login`
- For the kits: Playwright (`web`), Vivado (`vivado-fpga`), Unity (`unity`) or Blender (`blender`), as your project needs

## Try the board (no tokens)

```bash
tools/demo.sh
```

Open http://127.0.0.1:7777. The demo project runs on a fake `claude`, so drafts, builds, explanations and the chat all work offline.

The board has eight views and a chat:

- **Status**: the current iteration and what is waiting on you (yellow), what is running (blue) and errors (red). Also the spend against the budgets and the next feature.
- **Plan**: each iteration's requirements, design, decisions, pipeline, issues and runs, in folding panels.
- **Pipeline**: the live build, with each agent's state, loops, spend and current activity. Pick any earlier run to see it as it ran, with its own pipeline snapshot.
- **How it works**: the documented blocks of the product, grouped by area and searchable. The map shows one block's neighbours, the areas, or everything, now or as of any closed version.
- **Decisions**: your decisions, Claude's implementation choices (you can reopen them) and accepted warnings, with history.
- **Issues**: every problem reported while trying a build, across iterations, with each fix attempt.
- **Knowledge**: what the chat taught you, by version.
- **Versions**: each version with its iterations and decisions. **Run** starts the product as that version shipped it; this depends on the kit. You can also compare versions.
- **Chat**: every *Ask* button opens it with that element as context. It proposes actions that you apply, and it never decides for you.

Spend is shown in dollars at the API list prices of each model, with the raw tokens alongside. A Claude subscription is not charged; the dollars make models comparable and drive the budgets.

## Use it in a project

Clone this repository anywhere and link the skill once:

```bash
mkdir -p ~/.claude/skills && ln -s "$(pwd)/skills/forge" ~/.claude/skills/forge
```

Then, in the project folder (a git repository with at least one commit):

```bash
python3 ~/.claude/skills/forge/scripts/forge.py init --kit web --goal "What this version is for"
python3 ~/.claude/skills/forge/scripts/forge.py board
```

Drafts, builds, explanations and the chat call `claude -p` with your account. `forge.py chat status` says whether it is logged in.

Useful settings in `.forge/forge.yaml`:

- `budget` and `runner.usd_block_cap`: dollars per iteration, per version and per agent loop.
- `pricing`: override the API prices of a model family.
- `try_files`: files the product reads but git ignores (a key file, for example). They are linked into Try it and Run folders, never copied or committed.

Keys that Try it needs are kept in `~/.forge/env/`, outside both repositories, and are never given to the tests.

To upgrade a Forge v1 project, run `forge.py migrate` (a dry run), then `forge.py migrate --apply`.

## Layout

```
skills/forge/SKILL.md          what Claude does in a session
skills/forge/references/       iteration.md, kits.md, ledger-schema.md, formats.md
skills/forge/scripts/          forge.py (CLI) · ledger · iterations · runner · kits · chat · usage · board_server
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
FORGE_TOOL_TESTS=1 .venv/bin/pytest -k real_tool       # also runs Vivado, Unity and Blender
FORGE_V1_PROJECT=path/to/v1-project .venv/bin/pytest -k migrate_a_copy   # migrates a copy of a real v1 ledger
```
