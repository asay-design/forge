# Stage 3 · Run (build → validate loops)

Goal: execute the pipeline exactly as the user designed it, within budget, and hand back a clear report. You are the orchestrator: keep your own context thin — read the ledger and the agents' short reports, **not** the code they write.

## 3.1 Start

```bash
python3 <skill>/scripts/forge.py run start PIPE-V01
```

This checks the pipeline, snapshots it, records the commit and hash, creates one git worktree per agent (`.forge-worktrees/RUN-NNNN/AG-N`, branch `forge/RUN-NNNN/AG-N`) and prints the run ID. Agents work only in their worktree, so the user's checkout is never touched during a run.

## 3.2 Order

1. Agents with `role: tests` first (unless their tests already exist and were reviewed).
2. Builders next, respecting `depends_on` between their requirements. Builders with no dependency on each other run **in parallel** — send their Agent calls in the same message.

## 3.3 One loop for one agent

```
prompt RUN AG-N        → path to the rendered prompt (logs agent_started)
Agent(model, effort, prompt = file contents)
event RUN agent_finished agent=AG-N loop=L tokens=T
for each validator that feeds AG-N:
    prompt RUN VAL-K   → path (logs validator_started)
    Agent(model, effort, prompt = file contents)  → JSON
    write the JSON to runs/RUN/results/VAL-K-L.json
    validator-result RUN VAL-K runs/RUN/results/VAL-K-L.json
```

- Pass the block's `model` and `effort` on the Agent call: the user chose them in the pipeline, which is an explicit instruction.
- `T` is the `total_tokens` from the agent's completion notice; omit it if you don't have it.
- `validator-result` prints a verdict per agent: `LOOP` (render the next prompt — it automatically includes the open flags), `DONE`, or `BUDGET` (stop that agent).
- Each loop is a **fresh** agent with a freshly rendered prompt, so every prompt that ran is saved under `runs/RUN/prompts/` and the run can be replayed.

Don't fix code yourself between loops, and don't edit tests. If an agent asks a question in its report, stop that agent's loop and bring the question to the user.

## 3.4 Finish

```bash
python3 <skill>/scripts/forge.py run finish RUN-NNNN
```

This writes `run.yaml`, updates requirement statuses and prints the run report. Show it (`formats.md`), then the status card.

## 3.5 What next (the user decides)

If flags are still open, offer an options table, for example:

| | Option | Pros | Cons |
|---|---|---|---|
| A | Rerun with more loops | No design change | More tokens; may repeat the same mistake |
| B | Raise model or effort for that agent (new pipeline revision) | Better odds on hard flags | Costs more per loop |
| C | Revise the requirement or criterion (back to stage 1) | Fixes a spec problem at the source | Re-review needed |
| D | The user fixes it by hand in the worktree | Full control, good learning | User's time |

When agents pass, the work is on their `forge/RUN-NNNN/AG-N` branches. Merging them is the user's call: show the branches and ask how to merge (into the current branch, as a PR, or not yet). Remove worktrees only when the user agrees.
