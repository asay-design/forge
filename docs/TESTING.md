# Forge — manual test plan

Run this in a **new Claude Code session** (desktop Code tab) opened on a throwaway project. Tick each box; note anything that differs from **Expect**.

**Tokens:** steps marked **◆** use your Claude plan. Everything else is free: Python scripts and the local board, no model involved. The one real run (part F) uses Haiku at low effort to keep it small.

---

## A · Setup (terminal, free)

```bash
mkdir -p path/to/my-project && cd path/to/my-project
git init -q && mkdir src tests && touch src/__init__.py tests/__init__.py
git add -A && git commit -qm "empty project"
ls -la ~/.claude/skills/forge     # should point to path/to/forge/skills/forge
```

- [ ] A1 · The link exists. Worktrees need at least one commit, so the commit above matters.
- [ ] A2 · Open a **new** Code-tab session with `path/to/my-project` as its folder.

## B · Skill loads, stage 0 ◆

| # | Say in the new chat | Expect |
|---|---|---|
| B1 | `Let's plan a small feature with Forge` | Claude runs `forge.py status`, finds no `.forge/`, and offers `init` |
| B2 | `yes, call it Slugify` | `.forge/` created; status card shows V-01 · stage 0 |
| B3 | Answer its interview briefly | A profile is saved; questions come one at a time, not a long survey |
| B4 | `Should slugify keep accents (é→e) or drop them?` | An options table with pros, cons and effort, saved as `DEC-001` with status open. **Claude does not pick one** |
| B5 | Pick an option in chat, with your reason | `DEC-001` decided, with your words as the rationale |

## C · Stage 1 requirements ◆

| # | Do | Expect |
|---|---|---|
| C1 | `Requirement: slugify("Hello World!") returns "hello-world"` | `REQ-001` with proposed acceptance criteria and review notes. **No application code written** |
| C2 | `Start the Forge board` | Board starts in the background; you get http://127.0.0.1:7777 |
| C3 | Board → Requirements → open REQ-001 → answer each review note → **Approve** | Answer shows ✓; Approve works only once every note is answered |
| C4 | **Freeze version** | V-01 frozen; Overview stage 1 gates all ✓ |

## D · Board features (free, unless marked)

- [ ] D1 · Overview → click any `REQ-`/`DEC-` link: it opens that item and highlights it.
- [ ] D2 · Overview → **Set budget** → 150000: the card shows "0 of 150k budget".
- [ ] D3 · REQ-001 → click **Discussion with Claude** to expand it → write a question → **Send**: chip "Waiting for Claude".
- [ ] D4 ◆ · In chat: `Forge: answer discussions`. Expect: within about 2 s the reply appears on the board, with bullets and under 180 words.
- [ ] D5 · Write a conclusion → **Record conclusion**: green "Conclusion" message.
- [ ] D6 ◆ · In chat: `continue`. Expect: Claude proposes edits from your conclusion and **waits for your OK** before changing REQ-001.
- [ ] D7 · Terminal: `python3 path/to/forge/skills/forge/scripts/forge.py discuss REQ-001` prints the whole thread.

## D2 · Groups, model hints, hazards, keys (free, unless marked)

- [ ] H1 · Press `?`: the shortcut list opens. Esc closes it.
- [ ] H2 · Press `n`: a new-requirement dialog opens. In a criterion, Enter adds the next one. Ctrl+Enter saves.
- [ ] H3 · Write a second requirement with the **same Group** and the same Expected file as REQ-001 (e.g. `src/slugify.py`). Expect: both sit under one group header; each shows a red **critical** chip.
- [ ] H4 · Requirements → **Dependency map** (or press `m`). Expect: the shared file row is tinted ✕, "not analyzed" in the hazard table, Freeze disabled.
- [ ] H5 ◆ · Copy the **Ask Claude** line, paste it in chat. Expect: Claude runs `forge.py hazards`, records a hazard with a suggested fix, and **doesn't change the requirements** until you confirm.
- [ ] H6 · Resolve the hazard on the requirement card (type what you decided → **Resolve**). Expect: critical count drops; Approve becomes available.
- [ ] H7 · Edit a requirement → Suggested model `opus` with a reason. Later in E, put it on a haiku agent. Expect: a pre-flight warning and an ! on the chip; **Use opus** in the agent panel fixes it.
- [ ] H8 · `j`/`k` move the highlight, `e` edits, `a` approves, `g p` opens the pipeline.

## I · Editing, review answers, locked tests (free)

Do these on the demo board first (`tools/demo.sh`, V-01 · `PIPE-V01-2`), then repeat I1–I3 on your forge-test board.

- [ ] I1 · Requirements → open a requirement in a version in planning, whatever its status (draft, reviewed, approved, dropped): **Edit** is there. In a frozen version: "Locked" (lock icon) instead, and `e` says why.
- [ ] I2 · A requirement with two review notes: type an answer in both, click **Save** on only one. Expect: the other answer is still typed, and the header says "1 unsaved". With two unsaved: **Save all answers**.
- [ ] I3 · The discussion starts collapsed: one line with message count, "Waiting for Claude" or "Concluded". Click it to expand; `c` expands and focuses the reply box.
- [ ] I4 · Pipeline: `t` adds a **test writer** (dashed), `v` a **checker**, `a` a **builder**. Drag from the test writer's dot to a checker: a dashed "locked tests" line with a lock icon. The test writer's panel lists the criteria it will write tests for.
- [ ] I5 · Select a checker → **Extra instructions**: `Use no more than 3 API calls; raise a flag if not done by then` → Save. The block shows "✎ instructions".
- [ ] I6 · **▶ Start run → Simulate run** on `PIPE-V01-2`. Expect in Runs: AG-3 "WRITE · locked v1" first; AG-1's first check thrown away with "AG-1 changed locked tests".
- [ ] I7 · Within 90 s a **Needs you** flag appears (Flags). Open it → **Reopen AG-3's tests** with an empty reason: refused. Type a reason → Reopen. Expect: Runs shows "REOPEN 1 · locked v2" and the Locked tests card quotes your reason.
- [ ] I8 · The run ends **pass**; the overview's next step is no longer waiting on you.

## J · Taking things back (free)

Demo board (`tools/demo.sh`).

- [ ] J1 · Decisions → open a decided one → **Change my choice**. Expect: back under "Waiting for you", your old option picked and your reason filled in, and a "Before (reopened …)" line. Decide again.
- [ ] J2 · Header **↶ Undo** (or `u`, or Ctrl+Z, or the toast's Undo): the last change comes back. Do it a few times in a row: each undoes the one before.
- [ ] J3 · **Delete** an open decision (V-02's DEC-003) → confirm → it's gone; Undo → it's back. Delete DEC-001: refused, it's part of V-01's record.
- [ ] J4 · V-02 → new requirement → **Delete** it. The next new requirement gets a new ID (not the deleted one). Delete REQ-004: refused (REQ-006 depends on it), use Drop.
- [ ] J5 · Resolve a hazard → **Change** → save it empty: reopened. On an approved requirement with a critical hazard: refused until you Unapprove.
- [ ] J6 · Send a discussion message → **Withdraw** on it: gone. Undo: back.
- [ ] J7 · Edit a requirement on the board, then change the same file in your Claude session, then Undo: refused, naming the file (Undo never overwrites Claude's work).
- [ ] J8 · On your forge-test board after C4 (V-01 frozen, no run yet): Requirements → **Unfreeze** → back to planning, Edit is back. Freeze again before part E. On the demo's V-01 (it has a run): no Unfreeze.

## K · Pipeline canvas (free)

Demo board, Pipeline view.

- [ ] K1 · Click « on the Requirements panel and » on the inspector: each folds into a thin strip; click a strip to bring it back. Reload: still folded the way you left it.
- [ ] K2 · Mouse wheel over the canvas: zooms in and out around the cursor; the % in the toolbar follows. `0` back to 100%, `f` or **Fit** shows every block.
- [ ] K3 · Zoomed out, drag a block and wire two blocks from a dot: both follow the mouse exactly.
- [ ] K4 · **Simulate run**, wait for it to end. Each block shows "Nk tokens · n loops/checks · x% of the run"; hover it for each loop. The toolbar shows the run's total, which matches Runs and the overview budget card.

## L · Panels, blocks, icons (free)

- [ ] L1 · The » / « button at the bottom of the left menu folds it to its icons (counts become small badges, names show on hover) and back. The Runs list folds the same way. Each stays as you left it after a reload.
- [ ] L2 · No 🔒 emoji anywhere: locks are line icons in the page's ink (pipeline edges, blocks, Runs, requirements).
- [ ] L3 · Pipeline: give a builder many requirements and a long name. Expect: the block widens (up to a limit) and grows taller, shows every requirement, and the block below moves down instead of being covered.
- [ ] L4 · Select a test writer → **Writes tests for** is folded; click it: only criterion IDs, each a link that opens its requirement. Links everywhere are plain text with a thin underline, not blue.

## M · Run statistics (free)

Demo board.

- [ ] M1 · During **Simulate run**, watch the Duration tile and the run list for a minute: the time ticks every second and never goes blank.
- [ ] M2 · When the run ends: Runs shows **Statistics**, one row per block (builders, test writers, checkers) and a Total row. The tokens add up to the Tokens tile; checkers that didn't report tokens show "not reported".
- [ ] M3 · **Export CSV** downloads `RUN-NNNN-stats.csv` with the same rows; it opens in a spreadsheet.

## E · Stage 2 pipeline ◆

| # | Do | Expect |
|---|---|---|
| E1 | `Propose a pipeline: a test writer, a builder and a checker, all haiku · low` | Claude explains options; the pipeline is yours to place |
| E2 | Board → Pipeline → drag blocks, drag empty space to pan, scroll | Canvas scrolls and pans; position kept when you switch views and come back |
| E3 | Drag REQ-001 onto the builder; wire a validator to it from its dot; command `python3 -m unittest`; tests `tests/**` | Edge drawn; inspector updates |
| E4 | Leave a test criterion unchecked → **Save** | Pre-flight **error**: the criterion isn't covered. Fix it, save again → 0 errors |
| E5 | Builder with an empty "Files it may change" | Pre-flight **warning** |

## F · Stage 3 real run ◆ (the main token cost)

| # | Do | Expect |
|---|---|---|
| F1 | **▶ Start run** → copy → paste `Forge: run PIPE-V01` in chat | Claude records the run and starts agents with the models you chose |
| F1b | After the test writer finishes | Claude shows you its test files and **asks before locking**; then `forge.py tests RUN-0001` says "locked v1" |
| F2 | Watch Pipeline and Runs while it runs | Blocks pulse; loop boxes fill; event log grows live; duration ticks |
| F3 | `git branch` in the terminal | `forge/RUN-0001/AG-1` etc. exist; `main` untouched |
| F4 | Runs → **Prompts sent** → open one | The exact prompt the agent received |
| F5 | If a check failed | A `FLAG-…` appears; the next loop gets it back; clicking the flag ID opens its history |
| F6 | After the run | Overview budget card shows RUN-0001's tokens and the % of budget; requirement statuses passing or failing |
| F7 | Review the branches, merge them yourself, then **Release version** | V-01 released (button only enabled after a passing run with no open flags) |

## G · Memory across sessions ◆

- [ ] G1 · Close the session. Open a new one and say `Forge, where are we?`. Expect: the status card, and Claude continuing from it without re-asking settled things.
- [ ] G2 · Flags → **All**: the history of every flag, with its runs as links.

---

## Report back

Paste into this chat (the one that built Forge):

```
Failed: <step id> — <what happened> — <what you expected>
Felt wrong: <step id> — <comment>
Tokens: RUN-0001 = <n>  (Overview budget card)
```
