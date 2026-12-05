# Forge

User-in-the-loop development with Claude Code. You make the decisions; Claude reviews, explains and executes. Everything is tracked in a `.forge/` ledger inside your project.

| Stage | You | Claude |
|---|---|---|
| 0 · Strategy | Answer a short interview, choose between options | Lays out options with pros and cons |
| 1 · Prerequisites | Write requirements, answer review notes, approve | Reviews as a peer, proposes acceptance criteria |
| 2 · Pipeline | Place agents and validators, pick model and effort | Runs pre-flight checks |
| 3 · Run | Start the run, decide what to do with failures | Orchestrates build → validate loops within budget |

## Try the board (no tokens spent)

```bash
tools/demo.sh
```

Open http://127.0.0.1:7777. It runs on a throwaway copy of `examples/weather-app` in `.demo/`, with a **Simulate run** button so you can watch a run without calling any model.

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
