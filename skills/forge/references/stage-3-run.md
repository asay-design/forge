# Stage 3 · Run (build → validate loops)

Goal: execute the pipeline exactly as the user designed it, within budget, and hand back a clear report. You are the orchestrator: keep your own context thin — read the ledger and the agents' short reports, **not** the code they write.

## 3.1 Start

```bash
python3 <skill>/scripts/forge.py run start PIPE-V01
```

This checks the pipeline, snapshots it, records the commit and hash, creates one git worktree per agent (`.forge-worktrees/RUN-NNNN/AG-N`, branch `forge/RUN-NNNN/AG-N`) and prints the run ID. Agents work only in their worktree, so the user's checkout is never touched during a run.

## 3.2 Order

1. **Test writers** (`role: tests`) first: `prompt RUN AG-N` → Agent → `event RUN agent_finished agent=AG-N loop=1 tokens=T`.
2. **Lock their tests.** With `tests_review: user` (the default), show the user the files and the criterion → test mapping from the writer's report, and wait for their OK. Then:
   ```bash
   python3 <skill>/scripts/forge.py tests RUN lock AG-N
   ```
   This hashes the files, commits a copy into every builder worktree its checkers judge, and records `tests.lock.json`. A checker with `tests_by` can't record a result before this.
3. Builders next, respecting `depends_on` between their requirements. Builders with no dependency on each other run **in parallel** — send their Agent calls in the same message.

## 3.3 One loop for one agent

```
prompt RUN AG-N        → path to the rendered prompt (logs agent_started)
Agent(model, effort, prompt = file contents)
event RUN agent_finished agent=AG-N loop=L tokens=T
for each validator that feeds AG-N:
    prompt RUN VAL-K   → path (logs validator_started)
    Agent(model, effort, prompt = file contents)  → JSON
    write the JSON to runs/RUN/results/VAL-K-L.json
    validator-result RUN VAL-K runs/RUN/results/VAL-K-L.json --tokens T
```

- Pass the block's `model` and `effort` on the Agent call: the user chose them in the pipeline, which is an explicit instruction.
- `T` is the `total_tokens` from that agent's (or checker's) completion notice; omit it if you don't have it. The board shows each block's tokens on the pipeline after a run, and they count toward the budget.
- `validator-result` prints a verdict per agent: `LOOP` (render the next prompt — it automatically includes the open flags), `DONE`, `BUDGET` (stop that agent), or `WAIT` (a test dispute needs the user; see 3.3b).
- Before reading a checker's result, `validator-result` compares the locked tests in the builder's worktree. If any changed, the result is **void**: a `locked-tests` flag goes to the builder with the restore command, and the verdict is `LOOP`.
- Each loop is a **fresh** agent with a freshly rendered prompt, so every prompt that ran is saved under `runs/RUN/prompts/` and the run can be replayed.

Don't fix code yourself between loops, and don't edit tests. If an agent asks a question in its report, stop that agent's loop and bring the question to the user.

## 3.3b Test disputes (only the user moves the goal posts)

A checker that thinks a locked test doesn't match its criterion reports it in `disputes`. That opens a `dispute` flag, and the builder is **not** sent after that criterion. Stop and ask the user, showing the criterion, the test and the checker's reason (they can also rule on the board, under Flags):

| | Ruling | Command |
|---|---|---|
| A | The test is right: the builder must meet it | `forge.py tests RUN uphold --flags FLAG-N [--reason "their words"]` |
| B | The test must change | `forge.py tests RUN reopen AG-N --reason "their words" --flags FLAG-N`, then run the writer again (its prompt carries the reason), lock again (v2), and continue with the builder |

Never reopen or uphold on your own judgment, and never pass a reason the user didn't give. `forge.py tests RUN` shows the lock state and open disputes at any time.

## 3.4 Finish

```bash
python3 <skill>/scripts/forge.py run finish RUN-NNNN
```

This writes `run.yaml`, updates requirement statuses and prints the run report, including each test writer's lock version, every reopen with the user's reason, and any tampering caught. An open dispute makes the run `fail`. Show the report (`formats.md`), then the status card.

## 3.5 What next (the user decides)

If flags are still open, offer an options table, for example:

| | Option | Pros | Cons |
|---|---|---|---|
| A | Rerun with more loops | No design change | More tokens; may repeat the same mistake |
| B | Raise model or effort for that agent (new pipeline revision) | Better odds on hard flags | Costs more per loop |
| C | Revise the requirement or criterion (back to stage 1) | Fixes a spec problem at the source | Re-review needed |
| D | The user fixes it by hand in the worktree | Full control, good learning | User's time |

When agents pass, the work is on their `forge/RUN-NNNN/AG-N` branches. Merging them is the user's call: show the branches and ask how to merge (into the current branch, as a PR, or not yet). Remove worktrees only when the user agrees.
