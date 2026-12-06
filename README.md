# Forge

User-in-the-loop development with Claude Code. You make the decisions; Claude reviews, explains and executes. Everything is tracked in a `.forge/` ledger inside your project.

| Stage | You | Claude |
|---|---|---|
| 0 · Strategy | Answer a short interview, choose between options | Lays out options with pros and cons |
| 1 · Prerequisites | Write requirements, answer review notes, approve | Reviews as a peer, proposes acceptance criteria |
| 2 · Pipeline | Place test writers, builders and checkers, pick model and effort | Runs pre-flight checks |
| 3 · Run | Start the run, decide what to do with failures | Orchestrates build → validate loops within budget |

## Try the board (no tokens spent)

```bash
tools/demo.sh
```

Open http://127.0.0.1:7777. It runs on a throwaway copy of `examples/weather-app` in `.demo/`, with a **Simulate run** button so you can watch a run without calling any model.

On the board:
- Every ID (`RUN-…`, `FLAG-…`, `REQ-…`, `DEC-…`, `PIPE-…`, `V-…`) is a link to that item, in its version.
- Each requirement and decision has a **Discussion with Claude**, kept in `.forge/discussions/`.
- The overview shows **tokens per run and per version**, against an optional version budget.
- Every side panel folds (« »): the menu down to its icons, the pipeline's requirements and inspector, the list of runs.
- The pipeline canvas: drag empty space to pan, mouse wheel to zoom (`+` `-` `0`, `f` to fit). Blocks grow to fit their requirements. After a run, each block shows the tokens it used and its share of the run.
- Requirements can have a **group**, a **suggested model** (pre-flight warns on a mismatch) and **hazards**. Requirements → **Dependency map** shows which requirements expect to change the same files.
- The pipeline has three blocks: a **test writer** turns the criteria into tests before anything is built, Forge **locks** them, **builders** can't change them, and **checkers** run them. If a checker thinks a test is wrong, it asks you (Flags → *The test is right* / *Reopen tests*). Every block takes **extra instructions**.
- Requirements stay editable until their version is frozen. Discussions start collapsed.
- When a run ends, Runs shows a **Statistics** table: per block, loops or checks, time, tokens and share, checks passed and failed, result, plus a total row. **Export CSV** downloads it.
- Every change you make on the board can be undone: **↶ Undo** in the header, `u` or Ctrl+Z. Decisions can be changed or deleted, requirements deleted (Drop keeps them as not wanted), and a frozen version unfrozen until its first run.
- Press `?` for keyboard shortcuts: `n` new requirement, `j`/`k`/`e`/`a` to move through, edit and approve requirements, `g`+letter to switch views, `Ctrl+S` to save a pipeline.

## Use the skill in any Claude Code session

Forge is a Claude Code skill (plus a plugin manifest). To make it available in every project, link it into your personal skills folder once:

```bash
mkdir -p ~/.claude/skills && ln -s path/to/forge/skills/forge ~/.claude/skills/forge
```

New sessions (terminal or the desktop app's Code tab) then pick it up when you mention Forge, requirements or a `.forge/` folder. You can also call it by name: `/forge`. The link means edits in this repo apply straight away. Regular claude.ai chats can't run it: it needs a local folder and Python.

### Instant replies in board discussions (optional)

By default, Claude answers board discussions in your session: say `Forge: answer discussions`. To get replies right inside the board, the board needs a `claude` command that is logged in:

```yaml
# .forge/forge.yaml
discuss:
  cli: claude        # or a full path; FORGE_CLAUDE_CLI overrides it
  model: sonnet
  effort: low
```

## Use it on a project

```bash
python3 skills/forge/scripts/forge.py init --name "My app"   # in the project root
python3 skills/forge/scripts/forge.py board                  # open the board
```

Then ask Claude to work with the Forge skill. Requirements: Python 3.10+ with PyYAML.

## Layout

| Path | What |
|---|---|
| `skills/forge/SKILL.md` | The skill: peer rules, stages, commands |
| `skills/forge/references/` | Stage guides, output formats, ledger schema |
| `skills/forge/scripts/forge.py` | Ledger CLI: IDs, checks, runs, events, flags |
| `skills/forge/scripts/board_server.py` | Local board server (127.0.0.1 only) |
| `skills/forge/scripts/simulate.py` | Fake run for demos |
| `skills/forge/board/` | Board UI (plain HTML/CSS/JS, no build) |
| `examples/weather-app/.forge/` | Worked example ledger |
