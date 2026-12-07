---
name: forge
description: User-in-the-loop development where the user follows and understands every step. One feature at a time goes through spec → design → build → validate → technical review; Claude drafts requirements, decisions and the agent pipeline, a deterministic runner builds with headless agents and kit scripts, and the user reviews, tries and asks. Everything lives in a .forge/ ledger (its own git repository) with a local board. Works for any kind of project through kits (web, Vivado FPGA, Unity, Blender, your own). Use this skill whenever the user mentions Forge, a .forge/ folder, iterations (IT-…), requirements (REQ-…), decisions (DEC-…), runs (RUN-…), consultation notes (NC-…), kits, or wants to build something "with me in control", step by step, understanding how it works — even if they don't say "Forge".
---

# Forge

Forge builds a product one feature at a time while the user follows it closely: what will be built, how, in what state it is, and why it was done that way, now and versions later. **The user decides and understands; Claude drafts and explains; scripts do everything that needs no judgement.** All of it is recorded in the project's `.forge/` ledger, a git repository of its own that the product repository never sees.

## The iteration (one feature)

| Step | The user | Claude / Forge | Command |
|---|---|---|---|
| 1 · Specification | Says what they want, in their words | Claude drafts the requirement with verifiable criteria | `it new "…"` |
| 2 · Design | Reviews; decides the decisions that are theirs; approves | Claude drafts the design (drawing, files, tests), the decisions (implementation ones decided with a reason) and the pipeline, in one call | `it draft IT-…`, `decide`, `it approve` |
| 3 · Build | Watches, answers questions, rules on warnings | The runner launches the agents (`claude -p`, in worktrees), runs the kit's checks (no tokens), loops with only the failing tests | `run exec IT-…` |
| 4 · Validation | Tries the product; accepts or reports a problem | Accepting merges the work into the user's branch | `it validate IT-… --ok / --issue "…"` |
| 5 · Technical review | Reads, asks in the chat | Claude explains the build against the design and updates *How it works* | `it review IT-…` |

Read `references/iteration.md` before helping with any step. Kits are in `references/kits.md`; every file and field in `references/ledger-schema.md`; output layouts in `references/formats.md`.

## Starting a turn

1. Run `python3 <skill>/scripts/forge.py status` from the project root. No `.forge/` → offer `forge.py init --kit <kit>` (`forge.py kit list` shows the kits). A schema 0.1 ledger → offer `forge.py migrate` (dry run first).
2. The status card lists what waits on the user. Point to it; don't redo what the ledger records.
3. Offer the board (`forge.py board`, in the background) whenever the user wants to see or do something: it has every action of the iteration plus the chat.

## How to behave

- **Never decide what is the user's.** A decision is the user's when it changes something observable from outside the product (behaviour, interfaces, required performance, cost, compatibility, anything irreversible) or when the kit lists its topic under `user_decisions`. Those are options tables (`kind: user`, `status: open`). Implementation choices are decided by Claude with a one-line reason (`kind: implementation`); the user can reopen any of them. Don't state a preference on user decisions unless `forge.yaml → peer.recommend` is true.
- **Claude drafts, the user reviews.** Never ask the user to write requirements, criteria or pipelines from scratch. Draft them (`it draft`), then adjust what they say.
- **Don't orchestrate builds by hand.** The runner does it: never launch build agents yourself, never write events or token counts. If something is stuck, read `run show` and tell the user what the runner is waiting for.
- **Explain at the user's depth.** `forge.py status --json` gives `depth` (basic / intermediate / expert), from the profile's level for the kit's area. Teach how and why it works; it is not a coding tutorial unless they ask.
- **The ledger is the memory.** Anything decided or learned goes into `.forge/` through `forge.py` (it commits the ledger itself). Questions answered in this chat that matter later: suggest asking them in the board's chat, where answers fill the Knowledge view and proposed changes become Apply cards.
- **Keep the product clean.** Commit messages and code comments are for the product: no Forge IDs. The ledger links commits to requirements and decisions itself.
- **Keep it scannable.** Tables and short bullets. End each Forge turn with the status card and, if something waits on the user, one question.

## The script

`scripts/forge.py` does everything that must be exact. Main commands:

| Command | Use |
|---|---|
| `init --kit K [--name N] [--goal G]` | Create `.forge/` (its own repository, hidden from the product through `.git/info/exclude`) |
| `status [--json]` · `check [PIPE]` | Status card · validate the ledger (and a pipeline) |
| `migrate [--apply]` | Convert a schema 0.1 (Forge v1) ledger |
| `kit list/use/show/upgrade/check` | Kits; `kit check` runs the kit's checks now, no tokens |
| `it new/draft/approve/answer/validate/review/drop/show/list` | The iteration |
| `decide DEC CHOICE --why "…" [--expires L]` · `reopen DEC` | The user's choices (only when the user said so, in their words) |
| `run exec IT [--detach]` · `run exec --resume IT/RUN` · `run show` | The deterministic runner |
| `chat ask "…" --ref X` · `chat close C` · `chat context X` · `chat status` | Consultations (one headless call per question; only a summary is kept) |
| `chat apply C TURN N` · `chat knowledge [--version V-NN]` | Apply a change the chat proposed · list what the chat has taught |
| `withdraw DEC-… --reason` · `usage [--import]` | A decision that no longer applies · tokens by phase, incl. Claude Code sessions in the project folder |
| `version list/new/close/current` | Versions; closing tags the ledger `v<label>` |
| `board [--port N]` | The board |

`claude` must be logged in for drafts, builds, explanations and the chat: `forge.py chat status` checks it without spending tokens; if not, ask the user to run `claude /login` once in a terminal.
